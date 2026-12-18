# -*- coding: utf-8 -*-
"""数据仓库路由

路由前缀: /api/v1/warehouse
"""
from typing import Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, String
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.deps import current_user, require_op
from app.data.models import DATA_TABLES, RegisteredTable, TableColumn
from app.datasets.models import DataSet, DataSetRelation, DataSetTable
from app.reports.scope_health import analyze_scope_configuration
from app.reports.models import Report
from app.users.models import User
from app.warehouse.schemas import (
    WAREHOUSE_LAYERS,
    ASSET_STATUSES,
    WarehouseAssetUpdateIn,
    ScopeHealthOut,
    ScopeClassificationIn,
    ScopeClassificationOut,
    WarehousePeriodConfigIn,
    WarehousePeriodConfigOut,
    WarehouseModelCreateIn,
    WarehouseModelUpdateIn,
    DatasetOutputFieldIn,
    WarehouseMetricCreateIn,
    WarehouseMetricUpdateIn,
    WarehouseMetricOut,
    WarehouseMetricDetailOut,
    MetricPaginatedOut,
    ImpactRefOut,
    AssetEndpointsOut,
    SyncHistoryOut,
    WarehouseFeatureFlagsOut,
    WarehouseAssetBatchLayerIn,
    WarehouseAssetBatchLayerOut,
    WarehouseLayerStatsOut,
    LineageGraphOut,
    QUALITY_RULE_TYPES,
    QUALITY_SEVERITIES,
    WarehouseQualityRuleIn,
    WarehouseQualityRuleUpdateIn,
    WarehouseQualityRuleOut,
    WarehouseQualityRunListOut,
    WarehouseQualityRunOut,
    QualityRunTriggerIn,
    QualityRunTriggerOut,
    QualityAlertSummaryOut,
    UcpSystemOut,
    UcpResourceOut,
    UcpResourceStatusOut,
    UcpResourcePreviewOut,
    ModelVersionOut,
    ModelVersionRollbackIn,
    ModelPreviewV2Out,
    WarehouseRunSummaryOut,
    WarehouseAlertRuleIn,
    WarehouseAlertRuleOut,
    DatasetReleaseIn,
    DatasetReleaseReadinessOut,
    DatasetReleaseHealthOut,
    ConversionReadinessOut,
    ConversionApprovalIn,
    ConversionApprovalOut,
    TreeHealthOut,
    ExecutionPlanIn,
    ExecutionPlanOut,
)
from app.warehouse.service import WarehouseService, get_warehouse_service
from app.datasets.authorization_contract import (
    ProductAuthorizationActionIn, ProductAuthorizationCreateIn, ProductAuthorizationOut, ProductAuthorizationUpdateIn,
    AuthorizationExecutionReadinessOut, PermissionMappingReadinessOut,
)
from app.warehouse.impact import get_impact_analyzer
from app.warehouse.lineage import (
    get_lineage_builder,
    DEFAULT_DEPTH,
    MAX_DEPTH,
    DEFAULT_LIMIT,
    MAX_LIMIT,
)
from app.warehouse.models import WarehouseQualityRule, WarehouseQualityRun, WarehouseQualityStatus, WarehouseAlertRule, WarehouseModelVersion, StandardizationRule, StandardizationTemplate
from app.warehouse.models import MetricResult, MetricRun, Dimension, DwsAggregateDefinition, MetricComponent, AutomationAuditEvent
from app.warehouse.quality_engine import _safe_ident
from app.warehouse.schemas import (
    STANDARDIZATION_RULE_TYPES,
    StandardizationRuleIn,
    StandardizationRuleUpdateIn,
    StandardizationRuleOut,
    StandardizationTemplateIn,
    StandardizationTemplateUpdateIn,
    StandardizationTemplateOut,
    TemplateLoadRequest,
)
from app.warehouse.service import get_standardization_rule_service, get_standardization_template_service
from app.warehouse.service import get_metric_compute_service, get_dimension_service, get_dws_aggregate_service
from app.warehouse.service.component_service import get_component_service
from app.warehouse.schemas import (
    PreviewRequest, DwdViewGenerateRequest, DwdViewGenerateOut,
    REFRESH_STRATEGIES, RefreshStrategyUpdateIn, RefreshStrategyOut,
)
from app.warehouse.schemas import (
    MetricComputeIn, MetricComputeOut, MetricRecalcIn,
    MetricResultOut, MetricRunOut, MetricResultsPaginatedOut,
    DimensionCreateIn, DimensionUpdateIn, DimensionOut, DimensionTreeNode, DimensionImpactOut,
    DwsAggregateDefinitionCreateIn, DwsAggregateDefinitionUpdateIn, DwsAggregateDefinitionOut,
    DwsViewGenerateRequest, DwsViewGenerateOut,
    DWS_AGGREGATIONS, DWS_TIME_GRAINS,
    SnapshotJobIn, SnapshotJobUpdateIn, SnapshotTriggerIn,
    ScdConfigIn, ScdConfigUpdateIn,
    AdsDefinitionIn, AdsDefinitionUpdateIn,
    # Z0104 ODS→DWD 自动化配置
    OdsDwdAutomationConfigCreate, OdsDwdAutomationConfigUpdate, OdsDwdAutomationConfigOut,
    # X05 指标自动化数仓开发
    MetricAutomationDiagnosisOut, MetricAutomationDwsDraftIn, MetricAutomationDwsDraftOut,
    MetricAutomationViewPreviewIn, MetricAutomationViewPreviewOut,
    MetricAutomationPublishIn, MetricAutomationPublishOut,
    MetricAutomationRollbackIn,
    MetricAutomationAdsDraftIn, MetricAutomationAdsDraftOut,
    MetricChangePlanOut, MetricAutomationTimelineOut,
    # 复合指标组件
    MetricComponentCreateIn, MetricComponentUpdateIn, MetricComponentOut,
    MetricComponentBatchIn,
    FormulaDecomposeIn, FormulaDecomposeOut,
)

from app.warehouse.standard_fields_router import router as standard_fields_router

router = APIRouter(prefix="/warehouse", tags=["数据仓库"])
router.include_router(standard_fields_router)


# ==================== 辅助 ====================

async def _publish_config_changed(table_name: str, change_type: str) -> None:
    """发布 ods_dwd_automation_config_changed 事件。"""
    try:
        from datetime import UTC, datetime as dt
        from app.automation.events import AutomationEvent, publish_event
        from app.core.db import get_session_factory
        async with get_session_factory()() as new_db:
            await publish_event(AutomationEvent(
                trigger_type="ods_dwd_automation_config_changed",
                biz_type="ods_table", biz_id=table_name,
                payload={"trigger_type": "ods_dwd_automation_config_changed", "table_name": table_name, "change_type": change_type,
                          "changed_at": dt.now(UTC).strftime("%Y-%m-%d %H:%M:%S")},
            ), new_db)
    except Exception:
        pass


async def _publish_metric_saved(metric_id: int) -> None:
    """发布 metric_saved 事件，触发 L4 级联检查。"""
    try:
        from datetime import UTC, datetime as dt
        from app.automation.events import AutomationEvent, publish_event
        from app.core.db import get_session_factory
        async with get_session_factory()() as new_db:
            await publish_event(AutomationEvent(
                trigger_type="metric_saved",
                biz_type="metric",
                biz_id=str(metric_id),
                payload={
                    "trigger_type": "metric_saved",
                    "metric_id": metric_id,
                    "changed_at": dt.now(UTC).strftime("%Y-%m-%d %H:%M:%S"),
                },
            ), new_db)
    except Exception:
        pass


def _svc(db: AsyncSession) -> WarehouseService:
    return get_warehouse_service(db)


def _validate_warehouse_layer(value: str | None) -> None:
    """校验 warehouse_layer 枚举值"""
    if value is not None and value not in WAREHOUSE_LAYERS:
        raise HTTPException(
            status_code=400,
            detail=f"无效的 warehouse_layer: {value}，允许值: {', '.join(WAREHOUSE_LAYERS)}",
        )


def _validate_asset_status(value: str | None) -> None:
    """校验 asset_status 枚举值"""
    if value is not None and value not in ASSET_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"无效的 asset_status: {value}，允许值: {', '.join(ASSET_STATUSES)}",
        )


# ==================== 二期 Feature Flag (Q0002) ====================

@router.get(
    "/features",
    summary="二期灰度开关",
    response_model=WarehouseFeatureFlagsOut,
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def get_features():
    """返回二期功能开关和 UCP 可用性，供前端统一读取。

    权限要求：warehouse.assets:V
    """
    from app.core.config import settings
    from app.warehouse.ucp_adapter import is_ucp_available

    return WarehouseFeatureFlagsOut(
        ucp_available=is_ucp_available(),
        phase2_enabled=settings.WAREHOUSE_PHASE2_ENABLED,
        quality_rules=settings.WAREHOUSE_FEATURE_QUALITY_RULES,
        lineage=settings.WAREHOUSE_FEATURE_LINEAGE,
        ucp_proxy=settings.WAREHOUSE_FEATURE_UCP_PROXY,
        modeling_v2=settings.WAREHOUSE_FEATURE_MODELING_V2,
        monitoring=settings.WAREHOUSE_FEATURE_MONITORING,
        layer_enhancement=settings.WAREHOUSE_FEATURE_LAYER_ENHANCEMENT,
        ods_dwd_automation=settings.WAREHOUSE_FEATURE_ODS_DWD_AUTOMATION,
        metric_automation=settings.WAREHOUSE_FEATURE_METRIC_AUTOMATION,
        l4_full_auto=settings.WAREHOUSE_FEATURE_L4_FULL_AUTO,
    )


# ==================== 数据资产 ====================

@router.get(
    "/assets/layer-stats",
    summary="分层概览统计",
    response_model=WarehouseLayerStatsOut,
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def get_layer_stats(db: AsyncSession = Depends(get_session)):
    """按分层统计资产数量，返回 7 层各自的资产数。

    权限要求：warehouse.assets:V
    """
    return await _svc(db).get_layer_stats()


@router.patch(
    "/assets/batch-layer",
    summary="批量修改资产分层",
    response_model=WarehouseAssetBatchLayerOut,
    dependencies=[Depends(require_op("warehouse.assets", "U"))],
)
async def batch_update_asset_layer(
    payload: WarehouseAssetBatchLayerIn,
    db: AsyncSession = Depends(get_session),
):
    """批量修改资产分层。

    校验：空列表 400、非法层级 400。
    部分表不存在时返回 200 + 成功/失败明细。
    权限要求：warehouse.assets:U
    """
    _validate_warehouse_layer(payload.warehouse_layer)
    result = await _svc(db).batch_update_asset_layer(
        table_names=payload.table_names,
        warehouse_layer=payload.warehouse_layer,
    )
    await db.commit()
    return result


@router.get("/scope-classifications/{table_name}", response_model=ScopeClassificationOut)
async def get_scope_classification(
    table_name: str = Path(..., pattern=r"^[a-z][a-z0-9_]{0,63}$"),
    user: User = Depends(require_op("warehouse.governance", "V")),
    db: AsyncSession = Depends(get_session),
) -> ScopeClassificationOut:
    from app.reports.scope_classification import read_scope_classification
    return await read_scope_classification(db, table_name)


@router.put("/scope-classifications/{table_name}", response_model=ScopeClassificationOut)
async def update_scope_classification(
    payload: ScopeClassificationIn,
    table_name: str = Path(..., pattern=r"^[a-z][a-z0-9_]{0,63}$"),
    user: User = Depends(require_op("warehouse.governance", "U")),
    db: AsyncSession = Depends(get_session),
) -> ScopeClassificationOut:
    from app.reports.scope_classification import approve_scope_classification
    return await approve_scope_classification(db, table_name, payload, user)


@router.get("/scope-health", response_model=list[ScopeHealthOut], dependencies=[Depends(require_op("warehouse.governance", "V"))])
async def scope_health(
    dataset_id: int | None = Query(None, ge=1),
    db: AsyncSession = Depends(get_session),
) -> list[ScopeHealthOut]:
    """返回不含业务原值的范围配置健康摘要。"""
    dataset_strategy = None
    if dataset_id is None:
        registered = (await db.execute(select(RegisteredTable).order_by(RegisteredTable.table_name))).scalars().all()
    else:
        dataset = await db.get(DataSet, dataset_id)
        if dataset is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="数据集不存在")
        dataset_strategy = dataset.scope_strategy
        registered = (
            await db.execute(
                select(RegisteredTable)
                .join(DataSetTable, DataSetTable.table_name == RegisteredTable.table_name)
                .where(DataSetTable.dataset_id == dataset_id)
                .order_by(RegisteredTable.table_name)
            )
        ).scalars().unique().all()

    roster = (await db.execute(
        select(RegisteredTable).where(RegisteredTable.table_name == "emp_realtime_roster")
    )).scalars().first()
    roster_model = DATA_TABLES.get("emp_realtime_roster")
    roster_physical = set(roster_model.__table__.columns.keys()) if roster_model is not None else set()
    roster_columns = (
        await db.execute(
            select(TableColumn).where(TableColumn.table_name == "emp_realtime_roster")
        )
    ).scalars().all()
    roster_roles = [column.scope_role for column in roster_columns
                    if column.scope_role and column.column_code in roster_physical]
    roster_available = (roster is not None and "employee_no" in roster_physical)

    output: list[ScopeHealthOut] = []
    for item in registered:
        columns = (
            await db.execute(select(TableColumn).where(TableColumn.table_name == item.table_name))
        ).scalars().all()
        role_columns = {column.scope_role: column.column_code for column in columns if column.scope_role}
        model = DATA_TABLES.get(item.table_name)
        physical_columns = list(model.__table__.columns.keys()) if model is not None else []
        effective_strategy = dataset_strategy or item.scope_strategy
        issues = analyze_scope_configuration(
            table_name=item.table_name,
            strategy=effective_strategy,
            role_columns=role_columns,
            physical_columns=physical_columns,
            roster_join_col=item.roster_join_col,
            roster_role_columns=roster_roles,
            roster_registered=roster_available,
        )
        dataset_count = await db.scalar(
            select(func.count(func.distinct(DataSetTable.dataset_id))).where(DataSetTable.table_name == item.table_name)
        )
        report_count = await db.scalar(
            select(func.count(Report.id)).where(Report.dataset_id.in_(
                select(DataSetTable.dataset_id).where(DataSetTable.table_name == item.table_name)
            ))
        )
        output.append(ScopeHealthOut(
            table_name=item.table_name,
            warehouse_layer=item.warehouse_layer,
            asset_status=item.asset_status,
            scope_strategy=effective_strategy,
            roster_join_configured=bool(item.roster_join_col),
            role_columns=sorted(set(role_columns)),
            dataset_count=int(dataset_count or 0),
            report_count=int(report_count or 0),
            issues=issues,
        ))
    return output


@router.get(
    "/assets",
    summary="数据资产列表",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def list_assets(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    keyword: str | None = Query(None),
    warehouse_layer: str | None = Query(None),
    subject_area: str | None = Query(None),
    source_system: str | None = Query(None),
    asset_status: str | None = Query(None),
    _: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """查询数据资产列表，支持分页和多条件筛选。

    权限要求：warehouse.assets:V
    """
    _validate_warehouse_layer(warehouse_layer)
    return await _svc(db).list_assets(
        page=page,
        page_size=page_size,
        keyword=keyword,
        warehouse_layer=warehouse_layer,
        subject_area=subject_area,
        source_system=source_system,
        asset_status=asset_status,
    )


@router.get(
    "/assets/{table_name}",
    summary="数据资产详情",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def get_asset(
    table_name: str,
    _: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """获取数据资产详细信息。

    返回基础信息、数仓属性、UCP 关联、运行信息。
    权限要求：warehouse.assets:V
    """
    result = await _svc(db).get_asset(table_name)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"资产不存在: {table_name}")
    return result


@router.put(
    "/assets/{table_name}/period-config",
    response_model=WarehousePeriodConfigOut,
    summary="更新月度资产期间配置",
    dependencies=[Depends(require_op("warehouse.assets", "U"))],
)
async def update_period_config(
    table_name: str,
    payload: WarehousePeriodConfigIn,
    db: AsyncSession = Depends(get_session),
):
    from app.data.dynamic_loader import register_period_table, register_source_table_model
    from app.data.models import RegisteredTable, TableColumn
    from app.data.ddl import DDLValidationError, add_source_column, validate_column_name

    rt = await db.scalar(select(RegisteredTable).where(RegisteredTable.table_name == table_name))
    if rt is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"资产不存在: {table_name}")
    if not rt.is_period:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="非月度资产不能配置期间字段")
    try:
        validate_column_name(payload.period_col)
    except DDLValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    if payload.period_source == "field":
        period_column = await db.scalar(
            select(TableColumn).where(
                TableColumn.table_name == table_name,
                TableColumn.column_code == payload.period_col,
            )
        )
        if period_column is None:
            await add_source_column(db, table_name, payload.period_col, "string")
            db.add(TableColumn(
                table_name=table_name,
                column_code=payload.period_col,
                column_label=payload.source_label or payload.period_col,
                data_type="string",
                is_pk_part=True,
                is_sensitive=False,
                        display_order=0,
                auto_discovered=True,
                agg_role="dimension",
            ))
            await db.flush()
            await register_source_table_model(db, table_name, force=True)
    rt.period_col = payload.period_col
    rt.period_source = payload.period_source
    await db.commit()
    await db.refresh(rt)
    register_period_table(rt, overwrite=True)
    return WarehousePeriodConfigOut(
        table_name=rt.table_name,
        period_col=rt.period_col,
        period_source=rt.period_source,
    )

@router.patch(
    "/assets/{table_name}",
    summary="更新数据资产",
    dependencies=[Depends(require_op("warehouse.assets", "U"))],
)
async def update_asset(
    table_name: str,
    payload: WarehouseAssetUpdateIn,
    db: AsyncSession = Depends(get_session),
):
    """更新数据资产的数仓属性。

    校验 warehouse_layer / asset_status 枚举值（非法值返回 400）。
    exclude_unset 模式下可清空 nullable 字段。
    权限要求：warehouse.assets:U
    """
    data = payload.model_dump(exclude_unset=True)

    # 枚举校验
    _validate_warehouse_layer(data.get("warehouse_layer"))
    _validate_asset_status(data.get("asset_status"))

    rt = await _svc(db).update_asset(table_name, data, exclude_unset=True)
    if rt is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"资产不存在: {table_name}")
    await db.commit()
    await db.refresh(rt)
    return await _svc(db).get_asset(table_name)


@router.get(
    "/assets/{table_name}/columns",
    summary="资产字段列表",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def list_asset_columns(
    table_name: str,
    include_hidden: bool = Query(False, description="字段管理时包含列表隐藏字段"),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """获取资产的字段列表。

    默认过滤技术列；不再提供人工可见性开关。
    始终过滤用户无权查看的敏感列。
    表不存在时返回 404。
    权限要求：warehouse.assets:V
    """
    columns = await _svc(db).get_asset_columns(
        table_name,
        user,
        include_hidden=include_hidden,
    )
    if columns is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"资产不存在: {table_name}")
    return {"table_name": table_name, "columns": columns}


@router.delete(
    "/assets/{table_name}",
    summary="删除草稿资产",
    dependencies=[Depends(require_op("warehouse.assets", "D"))],
)
async def delete_draft_asset(table_name: str, db: AsyncSession = Depends(get_session)):
    """删除仍为草稿状态的数据资产及其 DWD 孪生表。

    仅草稿可删；已发布资产必须先停用/下线，避免误删正在被报表或出口使用的表。
    被报表、成本分摊方案或数据源自动任务引用时返回 409。
    """
    from sqlalchemy import delete
    from sqlalchemy.exc import IntegrityError

    from app.allocation.models import AllocationScheme
    from app.data.ddl import drop_source_table
    from app.data.dynamic_loader import unregister_source_table_model
    from app.data.models import StandardFieldBinding
    from app.datasources.models import DataSource
    from app.datasources.sync_service import PERIOD_TABLES
    from app.datasets.models import DatasetOutputField

    rt = (
        await db.execute(select(RegisteredTable).where(RegisteredTable.table_name == table_name))
    ).scalar_one_or_none()
    if rt is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"资产不存在: {table_name}")
    if rt.is_builtin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="内置表不允许删除")
    if rt.asset_status != "draft":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="仅草稿状态的资产允许删除；已发布资产请先下线",
        )

    targets = [table_name]
    if table_name.startswith("ods_"):
        dwd_name = "dwd_" + table_name[4:]
        dwd_rt = (
            await db.execute(select(RegisteredTable).where(RegisteredTable.table_name == dwd_name))
        ).scalar_one_or_none()
        if dwd_rt is not None:
            if dwd_rt.asset_status != "draft":
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail=f"DWD 表 {dwd_name} 不是草稿状态，无法连同删除",
                )
            targets.append(dwd_name)

    datasets = (
        await db.execute(
            select(DataSet)
            .join(DataSetTable, DataSetTable.dataset_id == DataSet.id)
            .where(DataSetTable.table_name.in_(targets))
        )
    ).scalars().unique().all()
    dataset_ids = [ds.id for ds in datasets]
    for ds in datasets:
        used_tables = (
            await db.execute(
                select(DataSetTable.table_name).where(DataSetTable.dataset_id == ds.id)
            )
        ).scalars().all()
        if any(name not in targets for name in used_tables):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"资产已被数据集 {ds.name} 使用，无法删除草稿",
            )
    if dataset_ids:
        report_ref = (
            await db.execute(select(Report.id).where(Report.dataset_id.in_(dataset_ids)).limit(1))
        ).scalar_one_or_none()
        allocation_ref = (
            await db.execute(
                select(AllocationScheme.id).where(AllocationScheme.dataset_id.in_(dataset_ids)).limit(1)
            )
        ).scalar_one_or_none()
        if report_ref is not None or allocation_ref is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail="资产已被报表或成本分摊方案引用，无法删除",
            )

    column_ids = (
        await db.execute(
            select(TableColumn.id).where(TableColumn.table_name.in_(targets))
        )
    ).scalars().all()
    output_ids = []
    if dataset_ids:
        output_ids = (
            await db.execute(
                select(DatasetOutputField.id).where(DatasetOutputField.dataset_id.in_(dataset_ids))
            )
        ).scalars().all()
    if column_ids or output_ids:
        conditions = []
        if column_ids:
            conditions.append(StandardFieldBinding.table_column_id.in_(column_ids))
        if output_ids:
            conditions.append(StandardFieldBinding.dataset_output_field_id.in_(output_ids))
        await db.execute(delete(StandardFieldBinding).where(*conditions))

    for name in targets:
        await drop_source_table(db, name, cascade=True)
        unregister_source_table_model(name)
        PERIOD_TABLES.pop(name, None)
    await db.execute(delete(TableColumn).where(TableColumn.table_name.in_(targets)))
    if dataset_ids:
        await db.execute(delete(DataSet).where(DataSet.id.in_(dataset_ids)))
    await db.execute(delete(DataSource).where(DataSource.table_name.in_(targets)))
    await db.execute(delete(RegisteredTable).where(RegisteredTable.table_name.in_(targets)))
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="资产仍被其他治理对象引用，无法删除",
        ) from exc
    return {"ok": True}


# ==================== 来源与开放 (T0202) ====================

@router.get(
    "/assets/{table_name}/endpoints",
    response_model=AssetEndpointsOut,
    summary="资产级端点聚合（来源与开放）",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def get_asset_endpoints(
    table_name: str,
    db: AsyncSession = Depends(get_session),
):
    """获取资产关联的入仓来源、出仓目标、API 暴露和 UCP 资源摘要。

    从不返回 secret 明文。UCP 不可用时对应字段可空。
    """
    from app.datasources.models import DataSource, SyncRun
    from app.push.models import PushTarget
    from app.scheduler.models import JobRun as PushJobRun
    from app.warehouse.schemas import AssetEndpointsOut, ConnectionEndpointSummary

    # DataSource 拉取接口
    ds_q = select(DataSource).where(
        DataSource.table_name == table_name
    ).order_by(DataSource.created_at.desc())
    ds_list = (await db.execute(ds_q)).scalars().all()

    pulls: list[ConnectionEndpointSummary] = []
    for ds in ds_list:
        last_run_q = (
            select(SyncRun)
            .where(SyncRun.datasource_id == ds.id)
            .order_by(SyncRun.started_at.desc())
            .limit(1)
        )
        last_run = (await db.execute(last_run_q)).scalar()
        pulls.append(ConnectionEndpointSummary(
            endpoint_type="pull",
            endpoint_id=ds.id,
            name=ds.table_label or ds.table_name,
            owner="datasource",
            status="active" if ds.is_active else "inactive",
            is_active=ds.is_active,
            schedule=ds.schedule,
            last_run_at=last_run.started_at if last_run else ds.last_sync_at,
            last_status=last_run.status if last_run else ds.last_status,
            last_rows=last_run.rows if last_run else ds.last_rows,
            last_message=last_run.message if last_run else ds.last_message,
            has_secrets=bool(ds.secrets_encrypted),
            config_route="DatasourceEndpoints",
            summary_extra={
                "source_type": ds.source_type or "",
                "settings": ds.settings or {},
                "has_secret": {k: bool(v) for k, v in (ds.secrets_encrypted or {}).items()},
            },
        ))

    # PushTarget 推送接口
    pt_q = select(PushTarget).where(
        PushTarget.source_table == table_name
    ).order_by(PushTarget.created_at.desc())
    pt_list = (await db.execute(pt_q)).scalars().all()

    pushes: list[ConnectionEndpointSummary] = []
    exposes: list[ConnectionEndpointSummary] = []
    for pt in pt_list:
        last_run_q = (
            select(PushJobRun)
            .where(PushJobRun.business_id == pt.id, PushJobRun.kind == "push_target")
            .order_by(PushJobRun.started_at.desc())
            .limit(1)
        )
        last_run = (await db.execute(last_run_q)).scalar()

        ep = ConnectionEndpointSummary(
            endpoint_type="push" if pt.push_type != "api_expose" else "expose",
            endpoint_id=pt.id,
            name=pt.name or f"PushTarget #{pt.id}",
            owner="pushtarget",
            status="active" if pt.is_active else "inactive",
            is_active=pt.is_active,
            schedule=pt.settings.get("schedule") if pt.settings else None,
            last_run_at=last_run.started_at if last_run else pt.last_push_at,
            last_status=last_run.status if last_run else pt.last_status,
            last_rows=last_run.rows if last_run else pt.last_rows,
            last_message=last_run.message if last_run else pt.last_message,
            has_secrets=bool(pt.secrets_encrypted),
            config_route="DatasourceEndpoints",
            summary_extra={
                "push_type": pt.push_type or "",
                "mapping_count": len(pt.field_mappings) if pt.field_mappings else 0,
            },
        )
        if pt.push_type == "api_expose":
            exposes.append(ep)
        else:
            pushes.append(ep)

    # UCP 资源（降级：UCP 未合并/不可用时为空）
    ucp_resources: list[ConnectionEndpointSummary] = []
    try:
        from app.warehouse.ucp_adapter import get_asset_ucp_info
        ucp_info = await get_asset_ucp_info(db, table_name)
        if ucp_info and ucp_info.get("ucp_system_id"):
            ucp_resources.append(ConnectionEndpointSummary(
                endpoint_type="ucp_resource",
                endpoint_id=ucp_info.get("ucp_resource_id") or 0,
                name=ucp_info.get("ucp_resource_name") or "UCP 资源",
                owner="ucp",
                status="unknown",
                config_route=ucp_info.get("ucp_jump_url") or None,
                summary_extra={
                    "system_name": ucp_info.get("ucp_system_name", ""),
                    "resource_status": ucp_info.get("ucp_resource_status", ""),
                },
            ))
    except Exception:
        pass  # UCP 不可用时跳过

    return AssetEndpointsOut(
        table_name=table_name,
        pulls=pulls,
        pushes=pushes,
        exposes=exposes,
        ucp_resources=ucp_resources,
    )


# ==================== 同步历史聚合 (T0210) ====================

@router.get(
    "/assets/{table_name}/sync-history",
    response_model=SyncHistoryOut,
    summary="资产同步/推送历史聚合",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def get_asset_sync_history(
    table_name: str,
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_session),
):
    """获取资产相关的同步/推送历史，按时间倒序。

    聚合 DataSource JobRun 和 PushTarget JobRun。
    """
    from app.datasources.models import DataSource
    from app.push.models import PushTarget
    from app.scheduler.models import JobRun

    entries: list[dict] = []

    # DataSource 同步历史
    ds_q = select(DataSource).where(DataSource.table_name == table_name)
    ds_list = (await db.execute(ds_q)).scalars().all()
    for ds in ds_list:
        runs_q = (
            select(JobRun)
            .where(JobRun.business_id == ds.id, JobRun.kind == "datasource_sync")
            .order_by(JobRun.started_at.desc())
            .limit(limit)
        )
        runs = (await db.execute(runs_q)).scalars().all()
        for r in runs:
            entries.append({
                "source_type": "datasource",
                "source_name": ds.table_label or ds.table_name,
                "source_id": ds.id,
                "run_id": r.id,
                "status": r.status,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
                "rows": r.rows,
                "message": r.message,
                "triggered_by": r.triggered_by,
            })

    # PushTarget 推送历史
    pt_q = select(PushTarget).where(PushTarget.source_table == table_name)
    pt_list = (await db.execute(pt_q)).scalars().all()
    for pt in pt_list:
        runs_q = (
            select(JobRun)
            .where(JobRun.business_id == pt.id, JobRun.kind == "push_target")
            .order_by(JobRun.started_at.desc())
            .limit(limit)
        )
        runs = (await db.execute(runs_q)).scalars().all()
        for r in runs:
            entries.append({
                "source_type": "pushtarget",
                "source_name": pt.name or f"Push #{pt.id}",
                "source_id": pt.id,
                "run_id": r.id,
                "status": r.status,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
                "rows": r.rows,
                "message": r.message,
                "triggered_by": r.triggered_by,
            })

    # 按时间倒序
    entries.sort(key=lambda x: x.get("started_at") or "", reverse=True)
    entries = entries[:limit]

    return {"table_name": table_name, "entries": entries}


# ==================== 数据模型 ====================

async def _require_model_access(model_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)):
    from app.datasets.models import DataSet
    from app.datasets.router import _dataset_acl_filter, _model_sources
    from app.permissions.scope_filter import _is_super_admin

    sources = _model_sources(user, model_id).subquery()
    query = select(DataSet, _dataset_acl_filter(user), sources.c.is_active, sources.c.granted).outerjoin_from(
        DataSet, sources, DataSet.id == model_id).where(DataSet.id == model_id)
    rows = (await db.execute(query)).all()
    if not rows:
        raise HTTPException(404, detail="模型不存在")
    granted = rows[0][1] and all(active is None or allowed for _, _, active, allowed in rows)
    if any(active is False for _, _, active, _ in rows) or (not granted and not await _is_super_admin(user, db)):
        raise HTTPException(403, detail={"code": "dataset_acl_denied", "message": "当前用户不具备数据集资源访问权"})
    return rows[0][0]


async def _require_model_sources(model_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)):
    from app.datasets.router import _can_use_model_sources

    if not await _can_use_model_sources(db, user, model_id=model_id):
        raise HTTPException(403, detail={"code": "dataset_acl_denied", "message": "当前用户不具备数据集资源访问权"})


async def _require_input_tables(db, user, tables, model_id=None):
    from app.datasets.models import DataSetTable
    from app.datasets.router import _can_use_model_sources

    names = {table["table_name"] for table in tables or []}
    if model_id and names:
        names.difference_update((await db.scalars(select(DataSetTable.table_name).where(
            DataSetTable.dataset_id == model_id))).all())
    if names and not await _can_use_model_sources(db, user, table_names=names):
        raise HTTPException(403, detail="当前用户不具备模型来源资源访问权")


@router.get(
    "/models",
    summary="数据模型列表",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def list_models(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    status: str | None = Query(None),
    warehouse_layer: str | None = Query(None),
    subject_area: str | None = Query(None),
    keyword: str | None = Query(None),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """查询数据模型列表，支持分页和多条件筛选。

    权限要求：warehouse.assets:V
    """
    return await _svc(db).list_models(
        user=user,
        page=page, page_size=page_size,
        status=status, warehouse_layer=warehouse_layer,
        subject_area=subject_area, keyword=keyword,
    )


@router.post(
    "/models",
    summary="创建数据模型",
    dependencies=[Depends(require_op("warehouse.assets", "C"))],
)
async def create_model(
    payload: WarehouseModelCreateIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """创建数据模型（默认 status=draft）。

    Pydantic 校验：name 必填、字段长度、枚举值。
    权限要求：warehouse.assets:C
    """
    await _require_input_tables(db, user, payload.model_dump()["tables"])
    try:
        result = await _svc(db).create_model(
            payload.model_dump(), user_id=user.id
        )
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get(
    "/models/{model_id}",
    summary="数据模型详情",
    dependencies=[Depends(require_op("warehouse.assets", "V")), Depends(_require_model_access)],
)
async def get_model(
    model_id: int,
    _: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """获取数据模型详情（含 tables、relations、output_fields）。

    权限要求：warehouse.assets:V
    """
    result = await _svc(db).get_model(model_id)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"模型不存在: {model_id}")
    return result


@router.patch(
    "/models/{model_id}",
    summary="更新数据模型",
    dependencies=[Depends(require_op("warehouse.assets", "U")), Depends(_require_model_access)],
)
async def update_model(
    model_id: int,
    payload: WarehouseModelUpdateIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """更新数据模型元数据。

    Pydantic 校验：字段类型、长度。
    权限要求：warehouse.assets:U
    """
    data = payload.model_dump(exclude_unset=True)
    await _require_input_tables(db, user, data.get("tables"), model_id)
    try:
        ds = await _svc(db).update_model(model_id, data)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if ds is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"模型不存在: {model_id}")
    await db.commit()
    await db.refresh(ds)
    return await _svc(db).get_model(model_id)


@router.post(
    "/models/{model_id}/publish",
    summary="发布数据模型",
    dependencies=[Depends(require_op("warehouse.assets", "U")), Depends(_require_model_sources)],
)
async def publish_model(
    model_id: int,
    payload: DatasetReleaseIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    return await release_dataset(model_id, payload, user, db)


@router.post(
    "/models/{model_id}/archive",
    summary="归档数据模型",
    dependencies=[Depends(require_op("warehouse.assets", "D")), Depends(_require_model_access)],
)
async def archive_model(
    model_id: int,
    db: AsyncSession = Depends(get_session),
):
    """归档数据模型。

    权限要求：warehouse.assets:D
    """
    ds = await _svc(db).archive_model(model_id)
    if ds is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"模型不存在: {model_id}")
    await db.commit()
    return {"id": ds.id, "status": ds.status}


@router.get(
    "/models/{model_id}/output-fields",
    summary="输出字段列表",
    dependencies=[Depends(require_op("warehouse.assets", "V")), Depends(_require_model_access)],
)
async def get_output_fields(
    model_id: int,
    _: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """获取模型输出字段列表（按 display_order 排序）。

    数据集不存在时返回 404。
    权限要求：warehouse.assets:V
    """
    try:
        return await _svc(db).get_output_fields(model_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put(
    "/models/{model_id}/output-fields",
    summary="保存输出字段",
    dependencies=[Depends(require_op("warehouse.assets", "U")), Depends(_require_model_access)],
)
async def save_output_fields(
    model_id: int,
    payload: list[DatasetOutputFieldIn],
    db: AsyncSession = Depends(get_session),
):
    """全量保存输出字段（先删后插）。

    Pydantic 校验字段长度、类型、必填项。
    逻辑校验：dataset 存在、source_alias 属于该模型、source_column 存在、output_code 唯一。
    权限要求：warehouse.assets:U
    """
    try:
        fields_data = [f.model_dump() for f in payload]
        result = await _svc(db).save_output_fields(model_id, fields_data)
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post(
    "/models/{model_id}/preview",
    summary="模型预览",
    dependencies=[Depends(require_op("warehouse.assets", "V")), Depends(_require_model_access)],
)
async def preview_model(
    model_id: int,
    payload: dict | None = None,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """预览模型数据。

    复用 DataSet SQL 构建器（run_dataset_query），支持多表 JOIN、权限过滤。
    limit 默认 20，最大 100。
    权限要求：warehouse.assets:V
    """
    limit = (payload or {}).get("limit", 20)
    return await _svc(db).preview_model(model_id, limit=limit, user=user)


# ==================== 指标管理 ====================

@router.get(
    "/metrics",
    summary="指标列表",
    response_model=MetricPaginatedOut,
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def list_metrics(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    keyword: str | None = Query(None),
    subject_area: str | None = Query(None),
    status: str | None = Query(None),
    _: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """查询指标列表（分页 + keyword/subject_area/status 筛选）。

    权限要求：warehouse.metrics:V
    """
    return await _svc(db).list_metrics(
        page=page, page_size=page_size,
        keyword=keyword, subject_area=subject_area, status=status,
    )


class MetricTranslateIn(BaseModel):
    model_config = {"extra": "forbid"}
    formula_expr: str = Field(min_length=1)
    dataset_id: int


class MetricTranslateOut(BaseModel):
    sql: str
    valid: bool
    errors: list[str] = []
    has_aggregate: bool = False


@router.post(
    "/metrics/translate-formula",
    summary="翻译 Excel 公式为 SQL",
    response_model=MetricTranslateOut,
    dependencies=[Depends(require_op("warehouse.metrics", "C"))],
)
async def translate_metric_formula(
    payload: MetricTranslateIn,
    db: AsyncSession = Depends(get_session),
):
    """将 Excel 公式预览翻译为 PostgreSQL SQL 表达式。

    不存储，仅返回翻译结果供前端实时预览。
    """
    from app.ai_formula.formula_to_sql import translate_formula_to_sql
    result = await translate_formula_to_sql(db, payload.formula_expr, payload.dataset_id)
    return MetricTranslateOut(**result)


@router.post(
    "/metrics",
    summary="创建指标",
    response_model=WarehouseMetricDetailOut,
    dependencies=[Depends(require_op("warehouse.metrics", "C"))],
)
async def create_metric(
    payload: WarehouseMetricCreateIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """创建指标（默认 status=draft）。

    Pydantic 校验：metric_type 枚举、字段长度。
    业务校验：metric_code 唯一、related_dataset_id 存在。
    权限要求：warehouse.metrics:C
    """
    try:
        result = await _svc(db).create_metric(
            payload.model_dump(), user_id=user.id
        )
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get(
    "/metrics/{metric_id}",
    summary="指标详情",
    response_model=WarehouseMetricDetailOut,
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def get_metric(
    metric_id: int,
    _: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """获取指标详情。

    权限要求：warehouse.metrics:V
    """
    result = await _svc(db).get_metric(metric_id)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"指标不存在: {metric_id}")
    return result


@router.patch(
    "/metrics/{metric_id}",
    summary="更新指标",
    response_model=WarehouseMetricDetailOut,
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def update_metric(
    metric_id: int,
    payload: WarehouseMetricUpdateIn,
    db: AsyncSession = Depends(get_session),
):
    """更新指标元数据（已归档指标不可编辑）。

    Pydantic 校验：metric_type 枚举。
    exclude_unset 模式支持清空 nullable 字段。
    权限要求：warehouse.metrics:U
    """
    try:
        m = await _svc(db).update_metric(
            metric_id, payload.model_dump(exclude_unset=True), exclude_unset=True
        )
        if m is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"指标不存在: {metric_id}")
        await db.commit()
        await db.refresh(m)
        return await _svc(db).get_metric(metric_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post(
    "/metrics/{metric_id}/publish",
    summary="发布指标",
    response_model=WarehouseMetricDetailOut,
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def publish_metric(
    metric_id: int,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """发布指标（仅 draft→published，记录 published_at/published_by）。

    权限要求：warehouse.metrics:U
    """
    try:
        result = await _svc(db).publish_metric(metric_id, user.id)
        if result is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"指标不存在: {metric_id}")
        await db.commit()
        await _publish_metric_saved(metric_id)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post(
    "/metrics/{metric_id}/archive",
    summary="归档指标",
    response_model=WarehouseMetricDetailOut,
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def archive_metric(
    metric_id: int,
    db: AsyncSession = Depends(get_session),
):
    """归档指标（仅 published→archived）。

    权限要求：warehouse.metrics:U
    """
    try:
        result = await _svc(db).archive_metric(metric_id)
        if result is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"指标不存在: {metric_id}")
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ==================== 数据血缘 (Q02) ====================

@router.get(
    "/lineage/table/{table_name}",
    summary="表级血缘图",
    response_model=LineageGraphOut,
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def lineage_table(
    table_name: str,
    depth: int = Query(DEFAULT_DEPTH, ge=1, le=MAX_DEPTH),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    db: AsyncSession = Depends(get_session),
):
    """获取表的上游来源和下游消费血缘图。

    上游：DataSource 同步、UCP 资源。
    下游：DataSet（使用该表）、Metric（依赖该表）、Report（消费该表）。
    数据来源复用 impact.py 的引用扫描，不重写查询逻辑。

    depth 默认 3，最大 5；limit 默认 50，最大 200。
    超限返回 truncated=true + truncation_message。
    权限要求：warehouse.governance:V
    """
    builder = get_lineage_builder(db)
    result = await builder.build_table_lineage(table_name, depth=depth, limit=limit)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"表不存在: {table_name}")
    return result


@router.get(
    "/lineage/field",
    summary="字段级血缘图",
    response_model=LineageGraphOut,
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def lineage_field(
    table_name: str = Query(...),
    column_code: str = Query(...),
    depth: int = Query(DEFAULT_DEPTH, ge=1, le=MAX_DEPTH),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    db: AsyncSession = Depends(get_session),
):
    """获取字段的上下游血缘图。

    复用 impact.py 的 scan_field 解析逻辑：
    DatasetOutputField.source_alias/source_column、
    DatasetCalculatedField.depends_on、Report config、
    WarehouseMetric.related_fields 等。
    字段匹配绑定 alias→table_name，防止跨表同名字段误报。

    depth 默认 3，最大 5；limit 默认 50，最大 200。
    超限返回 truncated=true + truncation_message。
    权限要求：warehouse.governance:V
    """
    builder = get_lineage_builder(db)
    result = await builder.build_field_lineage(table_name, column_code, depth=depth, limit=limit)
    if result is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"表或字段不存在: {table_name}.{column_code}",
        )
    return result


# ==================== 影响分析 ====================

@router.get(
    "/impact/table/{table_name}",
    summary="表影响分析",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def impact_table(
    table_name: str,
    db: AsyncSession = Depends(get_session),
):
    """扫描对该表的引用。

    表不存在时返回 404。
    权限要求：warehouse.assets:V
    """
    from app.data.models import RegisteredTable
    rt = (await db.execute(
        select(RegisteredTable).where(RegisteredTable.table_name == table_name)
    )).scalar_one_or_none()
    if rt is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"表不存在: {table_name}")

    analyzer = get_impact_analyzer(db)
    refs = await analyzer.scan_table(table_name)
    return {"table_name": table_name, "references": refs, "blocking": analyzer.has_blocking(refs)}


@router.get(
    "/impact/field",
    summary="字段影响分析",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def impact_field(
    table_name: str,
    column_code: str,
    db: AsyncSession = Depends(get_session),
):
    """扫描对该字段的引用。

    表/字段不存在时返回 404。
    字段匹配绑定 alias→table_name，防止跨表同名字段误报。
    权限要求：warehouse.assets:V
    """
    from app.data.models import RegisteredTable, TableColumn
    rt = (await db.execute(
        select(RegisteredTable).where(RegisteredTable.table_name == table_name)
    )).scalar_one_or_none()
    if rt is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"表不存在: {table_name}")
    col_exists = (await db.execute(
        select(TableColumn).where(
            TableColumn.table_name == table_name,
            TableColumn.column_code == column_code,
        )
    )).scalar_one_or_none()
    if col_exists is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"字段不存在: {table_name}.{column_code}")

    analyzer = get_impact_analyzer(db)
    refs = await analyzer.scan_field(table_name, column_code)
    return {
        "table_name": table_name, "column_code": column_code,
        "references": refs, "blocking": analyzer.has_blocking(refs),
    }


@router.get(
    "/impact/model/{dataset_id}",
    summary="模型影响分析",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def impact_model(
    dataset_id: int,
    db: AsyncSession = Depends(get_session),
):
    """扫描模型的下游引用（报表和指标）。

    模型不存在时返回 404。
    权限要求：warehouse.assets:V
    """
    analyzer = get_impact_analyzer(db)
    refs, exists = await analyzer.scan_model(dataset_id)
    if not exists:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"数据集不存在: {dataset_id}")
    return {"dataset_id": dataset_id, "references": refs, "blocking": analyzer.has_blocking(refs)}


# ==================== 数据质量 (Q03) ====================

def _validate_rule_type(value: str) -> None:
    if value not in QUALITY_RULE_TYPES:
        raise HTTPException(400, detail=f"无效的 rule_type: {value}，允许值: {', '.join(QUALITY_RULE_TYPES)}")


def _validate_severity(value: str) -> None:
    if value not in QUALITY_SEVERITIES:
        raise HTTPException(400, detail=f"无效的 severity: {value}，允许值: {', '.join(QUALITY_SEVERITIES)}")

VALID_ALERT_TYPES = {"quality_fail", "sync_fail", "build_fail", "metric_fail"}
async def _validate_quality_rule_metadata(
    db: AsyncSession,
    *,
    asset_type: str,
    asset_code: str,
    rule_type: str,
    rule_config: dict,
) -> dict:
    """Validate and normalize rule references against persisted warehouse metadata."""
    from app.data.models import RegisteredTable, TableColumn
    from app.datasets.models import DataSet, DataSetRelation, DataSetTable

    config = dict(rule_config or {})
    if rule_type == "relation_cardinality":
        if asset_type != "relation":
            raise HTTPException(422, detail="relation_cardinality 规则的 asset_type 必须为 relation")
        try:
            dataset_id = int(config.get("dataset_id"))
            relation_id = int(config.get("relation_id"))
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, detail="关系规则必须选择有效的数据集和关系") from exc
        dataset = await db.get(DataSet, dataset_id)
        relation = await db.get(DataSetRelation, relation_id)
        if dataset is None or relation is None or relation.dataset_id != dataset_id:
            raise HTTPException(422, detail="关系不存在或不属于所选数据集")
        if relation.cardinality not in ("1:1", "N:1"):
            raise HTTPException(422, detail="当前关系基数暂不支持质量校验")
        expected = config.get("expected_cardinality") or relation.cardinality
        if expected != relation.cardinality:
            raise HTTPException(422, detail="声明基数必须与数据集关系定义一致")
        tables = (await db.execute(select(DataSetTable).where(DataSetTable.dataset_id == dataset_id))).scalars().all()
        alias_to_table = {table.alias: table.table_name for table in tables}
        left_table = alias_to_table.get(relation.left_alias)
        right_table = alias_to_table.get(relation.right_alias)
        keys = relation.keys or []
        if not left_table or not right_table or not keys or any(not item.get("left") or not item.get("right") for item in keys):
            raise HTTPException(422, detail="关系键定义不完整或关联表不存在")
        key_rows = (await db.execute(select(TableColumn).where(TableColumn.table_name.in_([left_table, right_table])))).scalars().all()
        columns_by_table = {}
        for row in key_rows:
            columns_by_table.setdefault(row.table_name, set()).add(row.column_code)
        if any(item["left"] not in columns_by_table.get(left_table, set()) or item["right"] not in columns_by_table.get(right_table, set()) for item in keys):
            raise HTTPException(422, detail="关系键字段不存在于关联表元数据")
        registered = (await db.execute(select(RegisteredTable).where(RegisteredTable.table_name.in_([left_table, right_table])))).scalars().all()
        registered_by_table = {row.table_name: row for row in registered}
        left_period = config.get("left_period_column") or config.get("period_column") or (registered_by_table.get(left_table).period_col if registered_by_table.get(left_table) and registered_by_table.get(left_table).is_period else None)
        right_period = config.get("right_period_column") or config.get("period_column") or (registered_by_table.get(right_table).period_col if registered_by_table.get(right_table) and registered_by_table.get(right_table).is_period else None)
        if not left_period or not right_period:
            raise HTTPException(422, detail="关系规则必须配置真实存在的左右期间字段")
        if left_period not in columns_by_table.get(left_table, set()) or right_period not in columns_by_table.get(right_table, set()):
            raise HTTPException(422, detail="关系规则期间字段不存在于关联表元数据")
        config.update({"dataset_id": dataset_id, "relation_id": relation_id, "expected_cardinality": expected, "left_period_column": left_period, "right_period_column": right_period})
        return config

    if asset_type == "table":
        table = (await db.execute(select(RegisteredTable).where(RegisteredTable.table_name == asset_code))).scalar_one_or_none()
        if table is None:
            raise HTTPException(422, detail="质量规则目标表未登记")
        column = config.get("column")
        if rule_type in {"not_null", "unique", "enum", "date_format"} and column:
            exists = (await db.execute(select(TableColumn).where(TableColumn.table_name == asset_code, TableColumn.column_code == column))).scalar_one_or_none()
            if exists is None:
                raise HTTPException(422, detail="质量规则字段不存在于目标表元数据")
    elif asset_type == "field":
        table_name, _, column = asset_code.partition(".")
        if not table_name or not column:
            raise HTTPException(422, detail="字段资产编码必须为 table.column")
        exists = (await db.execute(select(TableColumn).where(TableColumn.table_name == table_name, TableColumn.column_code == column))).scalar_one_or_none()
        if exists is None:
            raise HTTPException(422, detail="字段资产不存在于表元数据")
    return config


VALID_ALERT_SEVERITIES = {"info", "warn", "error"}

def _validate_alert_type(value: str) -> None:
    if value not in VALID_ALERT_TYPES:
        raise HTTPException(400, detail=f"无效的 alert_type: {value}，允许值: {', '.join(sorted(VALID_ALERT_TYPES))}")

def _validate_alert_severity(value: str) -> None:
    if value not in VALID_ALERT_SEVERITIES:
        raise HTTPException(400, detail=f"无效的 alert severity: {value}，允许值: {', '.join(sorted(VALID_ALERT_SEVERITIES))}")


# --- Q0304: 质量规则列表 ---

@router.get(
    "/quality-rules",
    summary="质量规则列表",
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def list_quality_rules(
    asset_type: str | None = Query(None),
    asset_code: str | None = Query(None),
    rule_type: str | None = Query(None),
    enabled: bool | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
):
    """查询质量规则列表，支持按资产类型/编码/规则类型/启用状态筛选。

    权限要求：warehouse.governance:V
    """
    q = select(WarehouseQualityRule)
    if asset_type:
        q = q.where(WarehouseQualityRule.asset_type == asset_type)
    if asset_code:
        q = q.where(WarehouseQualityRule.asset_code == asset_code)
    if rule_type:
        q = q.where(WarehouseQualityRule.rule_type == rule_type)
    if enabled is not None:
        q = q.where(WarehouseQualityRule.enabled == enabled)
    q = q.order_by(WarehouseQualityRule.created_at.desc())

    total_q = select(WarehouseQualityRule)
    # apply same filters for count
    if asset_type:
        total_q = total_q.where(WarehouseQualityRule.asset_type == asset_type)
    if asset_code:
        total_q = total_q.where(WarehouseQualityRule.asset_code == asset_code)
    if rule_type:
        total_q = total_q.where(WarehouseQualityRule.rule_type == rule_type)
    if enabled is not None:
        total_q = total_q.where(WarehouseQualityRule.enabled == enabled)

    total = (await db.execute(total_q)).scalars().all()
    rows = (await db.execute(q.offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return {"total": len(total), "page": page, "page_size": page_size, "items": rows}


# --- Q0304: 质量规则详情 ---

@router.get(
    "/quality-rules/relation-metadata",
    summary="关系质量规则元数据选项",
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def quality_relation_metadata(db: AsyncSession = Depends(get_session)):
    from app.data.models import RegisteredTable, TableColumn
    from app.datasets.models import DataSet, DataSetRelation, DataSetTable
    datasets = (await db.execute(select(DataSet).where(DataSet.is_active.is_(True)).order_by(DataSet.id))).scalars().all()
    output = []
    for dataset in datasets:
        tables = (await db.execute(select(DataSetTable).where(DataSetTable.dataset_id == dataset.id))).scalars().all()
        alias_to_table = {table.alias: table.table_name for table in tables}
        table_names = list(alias_to_table.values())
        columns = (await db.execute(select(TableColumn).where(TableColumn.table_name.in_(table_names)))).scalars().all() if table_names else []
        columns_by_table = {}
        for column in columns:
            columns_by_table.setdefault(column.table_name, []).append({"code": column.column_code, "label": column.column_label})
        registered = (await db.execute(select(RegisteredTable).where(RegisteredTable.table_name.in_(table_names)))).scalars().all() if table_names else []
        registered_by_table = {row.table_name: row for row in registered}
        relations = (await db.execute(select(DataSetRelation).where(DataSetRelation.dataset_id == dataset.id).order_by(DataSetRelation.id))).scalars().all()
        relation_items = []
        for relation in relations:
            left_table = alias_to_table.get(relation.left_alias)
            right_table = alias_to_table.get(relation.right_alias)
            if not left_table or not right_table:
                continue
            relation_items.append({
                "id": relation.id, "left_alias": relation.left_alias, "right_alias": relation.right_alias,
                "left_table": left_table, "right_table": right_table, "cardinality": relation.cardinality,
                "keys": relation.keys or [],
                "left_columns": columns_by_table.get(left_table, []), "right_columns": columns_by_table.get(right_table, []),
                "left_period_column": registered_by_table[left_table].period_col if registered_by_table.get(left_table) and registered_by_table[left_table].is_period else None,
                "right_period_column": registered_by_table[right_table].period_col if registered_by_table.get(right_table) and registered_by_table[right_table].is_period else None,
            })
        output.append({"id": dataset.id, "name": dataset.name, "label": dataset.label, "relations": relation_items})
    return {"datasets": output}


@router.get(
    "/quality-rules/{rule_id}",
    summary="质量规则详情",
    response_model=WarehouseQualityRuleOut,
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def get_quality_rule(rule_id: int, db: AsyncSession = Depends(get_session)):
    rule = await db.get(WarehouseQualityRule, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"质量规则不存在: {rule_id}")
    return rule


# --- Q0305: 创建质量规则 ---

@router.post(
    "/quality-rules",
    summary="创建质量规则",
    response_model=WarehouseQualityRuleOut,
    status_code=201,
    dependencies=[Depends(require_op("warehouse.governance", "C"))],
)
async def create_quality_rule(
    payload: WarehouseQualityRuleIn,
    db: AsyncSession = Depends(get_session),
):
    _validate_rule_type(payload.rule_type)
    _validate_severity(payload.severity)
    data = payload.model_dump()
    data["rule_config"] = await _validate_quality_rule_metadata(
        db, asset_type=data["asset_type"], asset_code=data["asset_code"],
        rule_type=data["rule_type"], rule_config=data["rule_config"],
    )
    rule = WarehouseQualityRule(**data)
    db.add(rule)
    await db.flush()
    from app.warehouse.quality_service import rebuild_quality_rule_dependency_index
    await rebuild_quality_rule_dependency_index(db)
    await db.commit()
    await db.refresh(rule)
    return rule


# --- Q0305: 更新质量规则 ---

@router.patch(
    "/quality-rules/{rule_id}",
    summary="更新质量规则",
    response_model=WarehouseQualityRuleOut,
    dependencies=[Depends(require_op("warehouse.governance", "U"))],
)
async def update_quality_rule(
    rule_id: int,
    payload: WarehouseQualityRuleUpdateIn,
    db: AsyncSession = Depends(get_session),
):
    rule = await db.get(WarehouseQualityRule, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"质量规则不存在: {rule_id}")
    data = payload.model_dump(exclude_unset=True)
    if "severity" in data:
        _validate_severity(data["severity"])
    if "rule_config" in data:
        merged_config = dict(rule.rule_config or {})
        merged_config.update(data["rule_config"] or {})
        data["rule_config"] = await _validate_quality_rule_metadata(
            db, asset_type=rule.asset_type, asset_code=rule.asset_code,
            rule_type=rule.rule_type, rule_config=merged_config,
        )
    for k, v in data.items():
        setattr(rule, k, v)
    await db.flush()
    from app.warehouse.quality_service import rebuild_quality_rule_dependency_index
    await rebuild_quality_rule_dependency_index(db)
    await db.commit()
    await db.refresh(rule)
    return rule


# --- Q0306: 启用/禁用 ---

@router.post(
    "/quality-rules/{rule_id}/enable",
    summary="启用质量规则",
    response_model=WarehouseQualityRuleOut,
    dependencies=[Depends(require_op("warehouse.governance", "U"))],
)
async def enable_quality_rule(rule_id: int, db: AsyncSession = Depends(get_session)):
    rule = await db.get(WarehouseQualityRule, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"质量规则不存在: {rule_id}")
    rule.enabled = True
    from app.warehouse.quality_service import rebuild_quality_rule_dependency_index
    await rebuild_quality_rule_dependency_index(db)
    await db.commit()
    await db.refresh(rule)
    return rule


@router.post(
    "/quality-rules/{rule_id}/disable",
    summary="禁用质量规则",
    response_model=WarehouseQualityRuleOut,
    dependencies=[Depends(require_op("warehouse.governance", "U"))],
)
async def disable_quality_rule(rule_id: int, db: AsyncSession = Depends(get_session)):
    rule = await db.get(WarehouseQualityRule, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"质量规则不存在: {rule_id}")
    rule.enabled = False
    from app.warehouse.quality_service import rebuild_quality_rule_dependency_index
    await rebuild_quality_rule_dependency_index(db)
    await db.commit()
    await db.refresh(rule)
    return rule


# --- Q0306: 删除 ---

@router.delete(
    "/quality-rules/{rule_id}",
    summary="删除质量规则",
    status_code=204,
    dependencies=[Depends(require_op("warehouse.governance", "D"))],
)
async def delete_quality_rule(rule_id: int, db: AsyncSession = Depends(get_session)):
    """删除质量规则。关联的 quality_runs 保留历史记录（ON DELETE SET NULL）。"""
    rule = await db.get(WarehouseQualityRule, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"质量规则不存在: {rule_id}")
    await db.delete(rule)
    await db.flush()
    from app.warehouse.quality_service import rebuild_quality_rule_dependency_index
    await rebuild_quality_rule_dependency_index(db)
    await db.commit()
    return None


# --- Q0307-Q0309: 手动执行规则 ---

@router.post(
    "/quality-rules/{rule_id}/run",
    summary="手动执行质量规则",
    response_model=QualityRunTriggerOut,
    dependencies=[Depends(require_op("warehouse.governance", "U"))],
)
async def run_quality_rule(
    rule_id: int,
    payload: QualityRunTriggerIn | None = None,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
):
    """手动执行质量规则；关系基数检查必须显式指定期间。"""
    from app.warehouse.quality_service import run_quality_rule as execute_rule

    rule = await db.get(WarehouseQualityRule, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"质量规则不存在: {rule_id}")
    request = payload or QualityRunTriggerIn()
    if rule.rule_type == "relation_cardinality" and not request.period:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="relation_cardinality 手动检查必须指定 period（YYYYMM）")
    try:
        run, result = await execute_rule(
            db,
            rule_id,
            period=request.period,
            source_sync_batch_id=request.source_sync_batch_id,
            force=request.force,
            triggered_by=f"manual:{user.id}",
            user=user,
        )
    except LookupError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    await db.commit()
    await db.refresh(run)
    return QualityRunTriggerOut(run_id=run.id, status=result["status"], message=result.get("message", ""))


@router.get(
    "/quality-status",
    summary="查询按资产期间质量状态",
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def list_quality_status(
    asset_type: str | None = Query(None),
    asset_id: int | None = Query(None),
    period: str | None = Query(None),
    db: AsyncSession = Depends(get_session),
):
    query = select(WarehouseQualityStatus).order_by(WarehouseQualityStatus.updated_at.desc())
    if asset_type:
        query = query.where(WarehouseQualityStatus.asset_type == asset_type)
    if asset_id is not None:
        query = query.where(WarehouseQualityStatus.asset_id == asset_id)
    if period is not None:
        query = query.where(WarehouseQualityStatus.period == period)
    items = (await db.execute(query.limit(200))).scalars().all()
    return {"items": items}

@router.get(
    "/quality-status/impact",
    summary="Quality status impact and diagnostics",
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def get_quality_status_impact(
    asset_type: str = Query(...),
    asset_id: int | None = Query(None),
    asset_code: str | None = Query(None),
    period: str | None = Query(None),
    db: AsyncSession = Depends(get_session),
):
    if asset_id is None and not asset_code:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="asset_id or asset_code is required")
    dataset_ids: set[int] = set()
    if asset_type == "dataset" and asset_id is not None:
        dataset_ids.add(asset_id)
    elif asset_type == "report" and asset_id is not None:
        report = await db.get(Report, asset_id)
        if report:
            dataset_ids.add(report.dataset_id)
    elif asset_type == "relation" and asset_id is not None:
        relation = await db.get(DataSetRelation, asset_id)
        if relation:
            dataset_ids.add(relation.dataset_id)
    elif asset_type in {"table", "field"} and asset_code:
        table_name = asset_code.rsplit(".", 1)[0] if asset_type == "field" and "." in asset_code else asset_code
        dataset_ids.update((await db.execute(select(DataSetTable.dataset_id).where(
            (DataSetTable.table_name == table_name) | (DataSetTable.alias == table_name)
        ))).scalars().all())

    datasets = (await db.execute(select(DataSet).where(DataSet.id.in_(dataset_ids or [-1])))).scalars().all()
    reports = (await db.execute(select(Report).where(Report.dataset_id.in_(dataset_ids or [-1])))).scalars().all()
    status_query = select(WarehouseQualityStatus).where(WarehouseQualityStatus.asset_type == asset_type)
    if asset_id is not None:
        status_query = status_query.where(WarehouseQualityStatus.asset_id == asset_id)
    if asset_code:
        status_query = status_query.where(WarehouseQualityStatus.asset_code == asset_code)
    if period is not None:
        status_query = status_query.where(WarehouseQualityStatus.period == period)
    status_item = (await db.execute(status_query.order_by(WarehouseQualityStatus.updated_at.desc()).limit(1))).scalar_one_or_none()
    diagnostic = None
    if asset_type in {"relation", "table", "field"} and status_item is not None:
        run_query = select(WarehouseQualityRun).where(
            WarehouseQualityRun.period == status_item.period,
        ).order_by(WarehouseQualityRun.finished_at.desc())
        if asset_type == "relation" and asset_id is not None:
            run_query = run_query.where(WarehouseQualityRun.asset_id == asset_id)
        run = (await db.execute(run_query.limit(1))).scalar_one_or_none()
        if run:
            diagnostic = {
                "run_id": run.id,
                "status": run.status,
                "checked_count": run.checked_count,
                "failed_count": run.failed_count,
                "duplicate_key_count": run.duplicate_key_count,
                "missing_key_count": run.missing_key_count,
                "sample_key_hashes": run.sample_key_hashes or [],
                "message": run.message,
            }
    return {
        "asset_type": asset_type,
        "asset_id": asset_id,
        "asset_code": asset_code,
        "period": period or (status_item.period if status_item else None),
        "status": status_item,
        "dataset_count": len(datasets),
        "report_count": len(reports),
        "datasets": [{"id": item.id, "name": item.name, "label": item.label} for item in datasets],
        "reports": [{"id": item.id, "name": item.name, "dataset_id": item.dataset_id} for item in reports],
        "diagnostic": diagnostic,
    }


@router.post(
    "/quality-status/rebuild-index",
    summary="Rebuild quality status index",
    dependencies=[Depends(require_op("warehouse.governance", "E"))],
)
async def rebuild_quality_status_index(db: AsyncSession = Depends(get_session)):
    from app.warehouse.quality_service import rebuild_quality_rule_dependency_index

    dependency_count = await rebuild_quality_rule_dependency_index(db)
    status_count = (await db.execute(select(func.count(WarehouseQualityStatus.id)))).scalar_one()
    await db.commit()
    return {
        "status": "completed",
        "rebuilt_count": int(dependency_count),
        "status_count": int(status_count or 0),
        "message": "quality dependency index rebuilt",
    }

# --- Q0310: 质量运行历史 ---

@router.get(
    "/quality-runs",
    summary="质量运行历史",
    response_model=WarehouseQualityRunListOut,
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def list_quality_runs(
    rule_id: int | None = Query(None),
    asset_code: str | None = Query(None),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
):
    """查询质量运行历史，支持按规则、资产、状态筛选。

    权限要求：warehouse.governance:V
    """
    q = select(WarehouseQualityRun)
    if rule_id is not None:
        q = q.where(WarehouseQualityRun.rule_id == rule_id)
    if status:
        q = q.where(WarehouseQualityRun.status == status)
    if asset_code:
        q = q.join(WarehouseQualityRule, WarehouseQualityRun.rule_id == WarehouseQualityRule.id)\
            .where(WarehouseQualityRule.asset_code == asset_code)
    q = q.order_by(WarehouseQualityRun.started_at.desc())

    # count
    count_q = select(WarehouseQualityRun)
    if rule_id is not None:
        count_q = count_q.where(WarehouseQualityRun.rule_id == rule_id)
    if status:
        count_q = count_q.where(WarehouseQualityRun.status == status)
    total = len((await db.execute(count_q)).scalars().all())

    rows = (await db.execute(q.offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return {"total": total, "page": page, "page_size": page_size, "items": rows}


@router.get(
    "/quality-runs/{run_id}",
    summary="质量运行详情",
    response_model=WarehouseQualityRunOut,
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def get_quality_run(run_id: int, db: AsyncSession = Depends(get_session)):
    run = await db.get(WarehouseQualityRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"运行记录不存在: {run_id}")
    return run


# --- Q0313: 质量告警摘要 ---

@router.get(
    "/quality-alerts",
    summary="质量告警摘要",
    response_model=QualityAlertSummaryOut,
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def get_quality_alerts(db: AsyncSession = Depends(get_session)):
    """返回质量告警摘要：规则总数、失败/警告数、按 severity 分组统计。

    权限要求：warehouse.governance:V
    """
    from sqlalchemy import func, case

    rules = (await db.execute(select(WarehouseQualityRule))).scalars().all()
    total = len(rules)
    failed = sum(1 for r in rules if r.last_run_status in ("fail", "error"))
    warning = sum(1 for r in rules if r.last_run_status == "warn")

    by_sev = {"error": 0, "warn": 0, "info": 0}
    for r in rules:
        if r.last_run_status and r.last_run_status in ("fail", "error"):
            by_sev[r.severity or "warn"] = by_sev.get(r.severity or "warn", 0) + 1

    return QualityAlertSummaryOut(
        total_rules=total,
        failed_rules=failed,
        warning_rules=warning,
        by_severity=by_sev,
    )


# ==================== UCP 薄代理 (Q04) ====================

# Q0402: UCP 系统列表

@router.get(
    "/ucp/systems",
    summary="UCP 系统列表",
    response_model=list[UcpSystemOut],
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def list_ucp_systems():
    """获取 UCP 系统列表（只读摘要）。

    UCP 不可用时返回空列表。
    权限要求：warehouse.assets:V
    """
    from app.warehouse.ucp_adapter import list_systems as _list_systems
    return await _list_systems()


# Q0404: UCP 资源列表

@router.get(
    "/ucp/resources",
    summary="UCP 资源列表",
    response_model=list[UcpResourceOut],
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def list_ucp_resources(
    system_id: int | None = Query(None),
):
    """获取 UCP 资源列表（只读摘要），可按系统筛选。

    UCP 不可用时返回空列表。
    权限要求：warehouse.assets:V
    """
    from app.warehouse.ucp_adapter import list_resources as _list_resources
    return await _list_resources(system_id=system_id)


# Q0405: UCP 资源状态

@router.get(
    "/ucp/resources/{resource_id}/status",
    summary="UCP 资源状态",
    response_model=UcpResourceStatusOut,
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def get_ucp_resource_status(resource_id: int):
    """获取 UCP 资源状态摘要。

    UCP 不可用时返回降级状态。
    权限要求：warehouse.assets:V
    """
    from app.warehouse.ucp_adapter import get_resource_status as _get_status
    result = await _get_status(resource_id)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"UCP 资源不存在: {resource_id}")
    return result


# Q0406: UCP 资源预览

@router.get(
    "/ucp/resources/{resource_id}/preview",
    summary="UCP 资源预览",
    response_model=UcpResourcePreviewOut,
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def preview_ucp_resource(
    resource_id: int,
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
):
    """获取 UCP 资源预览数据，敏感字段自动脱敏。

    UCP 不可用时返回降级空数据。
    权限要求：warehouse.assets:V
    """
    from app.warehouse.ucp_adapter import preview_resource as _preview
    from app.permissions.masker import get_hidden_columns

    result = await _preview(resource_id, limit=limit)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"UCP 资源不存在: {resource_id}")
    return result


# ==================== 当前权限树健康校验 (X2121 local) ====================

@router.get("/tree-health", response_model=TreeHealthOut,
            dependencies=[Depends(require_op("warehouse.governance", "V"))])
async def tree_health(kind: str = Query(..., pattern="^(org|cost_center)$"), db: AsyncSession = Depends(get_session)):
    from app.data.models import CostCenterNode, OrgNode
    from app.warehouse.service.tree_health import analyze_tree
    model = OrgNode if kind == "org" else CostCenterNode
    nodes = (await db.execute(select(model).order_by(model.id))).scalars().all()
    return analyze_tree(kind, nodes)


# ==================== 数据产品授权合同 (X2122 local) ====================

@router.get("/models/{model_id}/authorization-contracts", response_model=list[ProductAuthorizationOut], dependencies=[Depends(require_op("warehouse.assets", "V")), Depends(_require_model_access)])
async def list_authorization_contracts(model_id: int, db: AsyncSession = Depends(get_session)):
    from app.datasets.authorization_contract import list_contracts
    return await list_contracts(db, model_id)


@router.get("/models/{model_id}/standard-fields", dependencies=[Depends(require_op("warehouse.assets", "V")), Depends(_require_model_access)])
async def list_model_standard_fields(model_id: int, db: AsyncSession = Depends(get_session)):
    """数据集的输出标准字段映射；供合同编辑器选择标准字段身份。"""
    from app.datasets.authorization_contract import _confirmed_output_bindings
    bindings = await _confirmed_output_bindings(db, model_id)
    result = []
    for code, entries in sorted(bindings.items()):
        if len(entries) != 1:
            continue
        output, _binding, field = entries[0]
        result.append({
            "standard_field_code": code,
            "standard_field_id": field.id,
            "output_code": output.output_code,
            "output_label": output.output_label,
            "data_type": output.data_type,
            "grain_level": field.grain_level,
            "permission_domain": field.permission_domain,
            "is_permission_anchor": field.is_permission_anchor,
        })
    return result


@router.post("/models/{model_id}/authorization-contracts", response_model=ProductAuthorizationOut, status_code=201, dependencies=[Depends(require_op("warehouse.assets", "U")), Depends(_require_model_access)])
async def create_authorization_contract(model_id: int, payload: ProductAuthorizationCreateIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)):
    from app.datasets.authorization_contract import create_contract
    return await create_contract(db, model_id, payload, user)


@router.put("/models/{model_id}/authorization-contracts/{contract_id}", response_model=ProductAuthorizationOut, dependencies=[Depends(require_op("warehouse.assets", "U")), Depends(_require_model_access)])
async def update_authorization_contract(model_id: int, contract_id: int, payload: ProductAuthorizationUpdateIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)):
    from app.datasets.authorization_contract import update_contract
    return await update_contract(db, model_id, contract_id, payload, user)


@router.post("/models/{model_id}/authorization-contracts/{contract_id}/approve", response_model=ProductAuthorizationOut, dependencies=[Depends(require_op("warehouse.assets", "U")), Depends(_require_model_access)])
async def approve_authorization_contract(model_id: int, contract_id: int, payload: ProductAuthorizationActionIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)):
    from app.datasets.authorization_contract import approve_contract
    return await approve_contract(db, model_id, contract_id, payload, user)


@router.get("/models/{model_id}/permission-mapping-readiness", response_model=PermissionMappingReadinessOut, dependencies=[Depends(require_op("warehouse.assets", "V")), Depends(_require_model_access)])
async def model_permission_mapping_readiness(model_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)):
    from app.datasets.authorization_contract import permission_mapping_readiness
    return await permission_mapping_readiness(db, model_id)


@router.get("/models/{model_id}/authorization-execution-readiness", response_model=AuthorizationExecutionReadinessOut, dependencies=[Depends(require_op("warehouse.assets", "V"))])
async def authorization_execution_readiness(model_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)):
    from app.datasets.authorization_contract import execution_readiness
    return await execution_readiness(db, model_id, user)


@router.post("/models/{model_id}/authorization-contracts/{contract_id}/retire", response_model=ProductAuthorizationOut, dependencies=[Depends(require_op("warehouse.assets", "U")), Depends(_require_model_access)])
async def retire_authorization_contract(model_id: int, contract_id: int, payload: ProductAuthorizationActionIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)):
    from app.datasets.authorization_contract import retire_contract
    return await retire_contract(db, model_id, contract_id, payload, user)


@router.get("/models/{model_id}/conversion-readiness", response_model=ConversionReadinessOut,
            dependencies=[Depends(require_op("warehouse.assets", "V")), Depends(_require_model_sources)])
async def conversion_readiness_route(
    model_id: int,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    from app.warehouse.service.conversion import conversion_readiness
    return await conversion_readiness(db, model_id, user)


@router.post("/models/{model_id}/conversion-readiness/approve", response_model=ConversionApprovalOut,
             dependencies=[Depends(require_op("warehouse.assets", "U")), Depends(_require_model_sources)])
async def approve_conversion_route(
    model_id: int,
    payload: ConversionApprovalIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    from app.warehouse.service.conversion import approve_conversion
    return await approve_conversion(db, model_id, payload, user)


# ==================== 标准字段输出发布准入 (X2126 local) ====================

@router.post("/models/{model_id}/execution-plan", response_model=ExecutionPlanOut,
             dependencies=[Depends(require_op("warehouse.assets", "V")), Depends(_require_model_access)])
async def compile_execution_plan_route(model_id: int, payload: ExecutionPlanIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_session)):
    from app.datasets.models import DataSet, DatasetOutputField
    from app.reports.execution_plan import compile_execution_plan
    from app.datasets.authorization_contract import execution_readiness
    dataset = await db.get(DataSet, model_id)
    if dataset is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "dataset_not_found", "message": "数据集不存在"})
    readiness = await execution_readiness(db, model_id, user)
    if not readiness.eligible:
        return ExecutionPlanOut(
            dataset_id=model_id, shape="blocked", detail_path="not_allowed", summary_path="not_allowed",
            output_fields=payload.output_fields, group_by=payload.group_by, aggregations=payload.aggregations,
            eligible=False, issues=readiness.issues,
        )
    fields = (await db.execute(select(DatasetOutputField).where(DatasetOutputField.dataset_id == model_id))).scalars().all()
    allowed = {field.output_code for field in fields}
    measures = {field.output_code for field in fields if field.agg_role == "measure"}
    identifying = {field.output_code for field in fields if field.output_code in {"employee_no", "employee_id", "employee_name", "phone", "mobile"}}
    return compile_execution_plan(model_id, payload, allowed_fields=allowed, measures=measures, identifying_fields=identifying, approved_summary=False)


@router.get("/models/{model_id}/release-readiness", response_model=DatasetReleaseReadinessOut,
            dependencies=[Depends(require_op("warehouse.assets", "V")), Depends(_require_model_access)])
async def dataset_release_readiness(model_id: int, db: AsyncSession = Depends(get_session)):
    from app.warehouse.service.release_gate import check_dataset_release
    return await check_dataset_release(db, model_id)


@router.get("/models/{model_id}/release-health", response_model=DatasetReleaseHealthOut,
            dependencies=[Depends(require_op("warehouse.assets", "V")), Depends(_require_model_access)])
async def dataset_release_health(model_id: int, db: AsyncSession = Depends(get_session)):
    from app.warehouse.service.release_gate import get_dataset_release_health
    return await get_dataset_release_health(db, model_id)


@router.post("/models/{model_id}/release", response_model=DatasetReleaseReadinessOut,
             dependencies=[Depends(require_op("warehouse.assets", "U")), Depends(_require_model_sources)])
async def release_dataset(model_id: int, payload: DatasetReleaseIn,
                         user: User = Depends(current_user),
                         db: AsyncSession = Depends(get_session)):
    from app.warehouse.service.release_gate import request_dataset_release
    return await request_dataset_release(db, model_id, payload.expected_version, user)


# ==================== 建模 V2 (Q05) ====================

# Q0507: 模型发布（增强：记录 diff_snapshot）

@router.post(
    "/models/{model_id}/publish-v2",
    summary="V2 发布模型（含差异快照）",
    dependencies=[Depends(require_op("warehouse.modeling", "U")), Depends(_require_model_sources)],
)
async def publish_model_v2(
    model_id: int,
    payload: DatasetReleaseIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    from datetime import datetime as dt
    from app.datasets.models import DataSet, DataSetTable, DataSetRelation
    from app.warehouse.service.release_gate import request_dataset_release

    await request_dataset_release(db, model_id, payload.expected_version, user, commit=False)
    ds = await db.get(DataSet, model_id)
    now = dt.utcnow()
    last = await db.scalar(select(func.max(WarehouseModelVersion.version)).where(
        WarehouseModelVersion.asset_type == "model", WarehouseModelVersion.model_id == model_id))
    new_version = max(last or 0, ds.release_version - 1) + 1

    # 构建完整快照
    tables_q = select(DataSetTable).where(DataSetTable.dataset_id == model_id)
    relations_q = select(DataSetRelation).where(DataSetRelation.dataset_id == model_id)
    tables_rows = (await db.execute(tables_q)).scalars().all()
    relations_rows = (await db.execute(relations_q)).scalars().all()

    fields_rows = await _svc(db).get_output_fields(model_id)

    snapshot = {
        "model": {
            "name": ds.name,
            "description": ds.description,
            "warehouse_layer": ds.warehouse_layer,
            "subject_area": ds.subject_area,
            "owner_name": ds.owner_name,
        },
        "tables": [{"table_name": t.table_name, "alias": t.alias} for t in tables_rows],
        "relations": [
            {
                "left_alias": r.left_alias,
                "right_alias": r.right_alias,
                "join_type": r.join_type,
                "cardinality": r.cardinality,
                "keys": r.keys,
            }
            for r in relations_rows
        ],
        "output_fields": fields_rows,
    }

    diff = {
        "published_by": user.id,
        "published_at": now.isoformat(),
        "version": new_version,
    }

    # 写入版本历史
    ver = WarehouseModelVersion(
        model_id=model_id, asset_type="model", asset_id=model_id,
        version=new_version,
        status="published",
        snapshot=snapshot,
        diff_snapshot=diff,
        published_by=user.id,
        published_at=now,
    )
    db.add(ver)

    ds.diff_snapshot = diff

    await db.commit()
    return {"id": ds.id, "status": ds.status, "version": ds.version, "diff_snapshot": ds.diff_snapshot}


# Q0507: 版本历史

@router.get(
    "/models/{model_id}/versions",
    summary="模型版本历史",
    response_model=list[ModelVersionOut],
    dependencies=[Depends(require_op("warehouse.modeling", "V")), Depends(_require_model_access)],
)
async def list_model_versions(model_id: int, db: AsyncSession = Depends(get_session)):
    """获取模型版本历史列表（按版本号降序）。

    权限要求：warehouse.modeling:V
    """
    from app.datasets.models import DataSet
    ds = await db.get(DataSet, model_id)
    if ds is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"模型不存在: {model_id}")

    q = (
        select(WarehouseModelVersion)
        .where(WarehouseModelVersion.model_id == model_id, WarehouseModelVersion.asset_type == "model")
        .order_by(WarehouseModelVersion.version.desc())
    )
    rows = (await db.execute(q)).scalars().all()

    if not rows:
        # 无版本历史：从 DataSet 当前状态构造 v1
        return [ModelVersionOut(
            version=ds.version or 1,
            status=ds.status or "published",
            published_at=ds.published_at,
            published_by=ds.published_by,
            diff_snapshot=ds.diff_snapshot,
        )]

    return [ModelVersionOut(
        version=r.version,
        status=r.status,
        published_at=r.published_at,
        published_by=r.published_by,
        diff_snapshot=r.diff_snapshot,
    ) for r in rows]


# Q0507: 版本回滚

@router.post(
    "/models/{model_id}/rollback",
    summary="回滚模型版本",
    dependencies=[Depends(require_op("warehouse.modeling", "U")), Depends(_require_model_access)],
)
async def rollback_model(
    model_id: int,
    payload: ModelVersionRollbackIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """回滚模型到指定版本。

    从 warehouse_model_versions 读取目标版本快照，
    恢复 DataSet 的 tables/relations/output_fields/model_meta。
    权限要求：warehouse.modeling:U
    """
    from app.datasets.models import DataSet, DataSetTable, DataSetRelation
    from sqlalchemy import text as sa_text
    from sqlalchemy.exc import IntegrityError

    ds = await db.get(DataSet, model_id)
    if ds is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"模型不存在: {model_id}")

    # 查找目标版本
    q = (
        select(WarehouseModelVersion)
        .where(
            WarehouseModelVersion.model_id == model_id,
            WarehouseModelVersion.asset_type == "model",
            WarehouseModelVersion.version == payload.target_version,
        )
    )
    target_ver = (await db.execute(q)).scalars().first()
    if target_ver is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"版本不存在: model={model_id}, version={payload.target_version}",
        )

    snap = target_ver.snapshot or {}
    await _require_input_tables(db, user, snap.get("tables"), model_id)

    # 恢复模型元数据
    model_meta = snap.get("model", {})
    if model_meta.get("name"):
        ds.name = model_meta["name"]
    ds.description = model_meta.get("description")
    ds.warehouse_layer = model_meta.get("warehouse_layer", ds.warehouse_layer)
    ds.subject_area = model_meta.get("subject_area")
    ds.owner_name = model_meta.get("owner_name")

    # 恢复 tables
    await db.execute(sa_text("DELETE FROM dataset_tables WHERE dataset_id = :did"), {"did": model_id})
    for t in snap.get("tables", []):
        db.add(DataSetTable(dataset_id=model_id, table_name=t["table_name"], alias=t["alias"]))

    # 恢复 relations
    try:
        from app.datasets.relations import validate_dataset_relation_keys

        validate_dataset_relation_keys(
            {table["alias"]: table["table_name"] for table in snap.get("tables", [])},
            snap.get("relations", []),
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=f"模型版本包含无效关联: {exc}") from exc
    await db.execute(sa_text("DELETE FROM dataset_relations WHERE dataset_id = :did"), {"did": model_id})
    for r in snap.get("relations", []):
        db.add(DataSetRelation(
            dataset_id=model_id,
            left_alias=r["left_alias"],
            right_alias=r["right_alias"],
            join_type=r.get("join_type", "left"),
            cardinality=r.get("cardinality", "1:1"),
            keys=r.get("keys", []),
        ))

    next_version = ds.version + 1
    try:
        fields = [DatasetOutputFieldIn.model_validate({
            key: value for key, value in row.items() if key not in {"id", "dataset_id", "created_at", "updated_at"}
        }).model_dump() for row in snap["output_fields"]]
        await db.flush()
        await _svc(db).save_output_fields(model_id, fields)
    except (KeyError, ValueError, IntegrityError) as exc:
        await db.rollback()
        raise HTTPException(409, detail="历史输出无效或存在确认绑定，无法覆盖当前模型") from exc

    ds.version = next_version
    ds.status = "draft"
    ds.diff_snapshot = target_ver.diff_snapshot

    await db.commit()
    return {"id": ds.id, "version": ds.version, "message": f"已回滚到版本 {payload.target_version}"}


# Q0509: V2 预览增强

@router.post(
    "/models/{model_id}/preview-v2",
    summary="V2 模型预览（SQL 生成 + 错误定位）",
    dependencies=[Depends(require_op("warehouse.modeling", "V")), Depends(_require_model_access)],
)
async def preview_model_v2(
    model_id: int,
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """V2 预览：返回生成的 SQL、关系解释文本、错误时定位到节点/连线。

    权限要求：warehouse.modeling:V
    """
    from app.datasets.models import DataSet, DataSetTable, DataSetRelation

    VALID_JOIN_TYPES = {"inner", "left", "right", "full"}

    ds = await db.get(DataSet, model_id)
    if ds is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"模型不存在: {model_id}")

    errors: list[dict] = []
    sql_parts: list[str] = []
    tables = (await db.execute(
        select(DataSetTable).where(DataSetTable.dataset_id == model_id)
    )).scalars().all()
    relations = (await db.execute(
        select(DataSetRelation).where(DataSetRelation.dataset_id == model_id)
    )).scalars().all()

    if not tables:
        errors.append({"node_id": f"dataset:{model_id}", "message": "模型未包含任何表"})
        return ModelPreviewV2Out(
            sql="", sql_explanation="",
            items=[], columns=[], total=0, errors=errors,
        )

    main = tables[0]
    main_tbl = _safe_ident(main.table_name)
    main_alias = _safe_ident(main.alias)
    sql_parts.append(f"FROM {main_tbl} AS {main_alias}")
    sql_explanation = f"主表: {main.table_name} (别名: {main.alias})"

    for rel in relations:
        left_t = next((t for t in tables if t.alias == rel.left_alias), None)
        right_t = next((t for t in tables if t.alias == rel.right_alias), None)
        if not left_t:
            errors.append({
                "node_id": f"relation:{rel.id}",
                "message": f"关联左表别名不存在: {rel.left_alias}",
            })
            continue
        if not right_t:
            errors.append({
                "node_id": f"relation:{rel.id}",
                "message": f"关联右表别名不存在: {rel.right_alias}",
            })
            continue

        jt = (rel.join_type or "left").lower()
        if jt not in VALID_JOIN_TYPES:
            errors.append({
                "node_id": f"relation:{rel.id}",
                "message": f"非法的 join_type: {rel.join_type}，允许值: {', '.join(sorted(VALID_JOIN_TYPES))}",
            })
            continue

        join_keyword = jt.upper() + " JOIN"
        right_tbl = _safe_ident(right_t.table_name)
        right_alias = _safe_ident(rel.right_alias)
        left_alias_safe = _safe_ident(rel.left_alias)

        join_clause = f"{join_keyword} {right_tbl} AS {right_alias} ON "
        key_parts = []
        for k in (rel.keys or []):
            if isinstance(k, dict):
                lf = _safe_ident(str(k.get("left", "")))
                rf = _safe_ident(str(k.get("right", "")))
                if lf and rf:
                    key_parts.append(f"{left_alias_safe}.{lf} = {right_alias}.{rf}")
        join_clause += " AND ".join(key_parts) if key_parts else "1=1"
        sql_parts.append(join_clause)
        sql_explanation += f"\n  {jt} JOIN {right_t.table_name} (别名: {rel.right_alias}) 关联键: {rel.keys}"

    sql = "SELECT * " + "\n".join(sql_parts) + f"\nLIMIT {limit}"
    # 尝试执行预览
    try:
        preview = await _svc(db).preview_model(model_id, limit=limit, user=user)
        if preview.get("error"):
            return ModelPreviewV2Out(sql="", sql_explanation="", items=[], columns=[], total=None,
                errors=[{"node_id": f"dataset:{model_id}", "message": preview["error"]}])
        return ModelPreviewV2Out(
            sql=sql,
            sql_explanation=sql_explanation,
            items=preview.get("items", []),
            columns=preview.get("columns", []),
            total=preview.get("summary", {}).get("result_count"),
            errors=errors,
        )
    except HTTPException:
        raise
    except Exception:
        errors.append({"node_id": f"dataset:{model_id}", "message": "预览执行失败，请检查模型与运行授权"})
        return ModelPreviewV2Out(
            sql=sql, sql_explanation=sql_explanation,
            items=[], columns=[], total=None, errors=errors,
        )


# ==================== 执行监控与告警 (Q06) ====================

# Q0602: 统一运行事件聚合

@router.get(
    "/runs",
    summary="仓内运行事件聚合",
    response_model=list[WarehouseRunSummaryOut],
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def list_warehouse_runs(
    run_type: str | None = Query(None, description="sync/quality/dataset_build/metric_run/snapshot"),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
):
    """聚合查询仓内运行记录。

    已实现：sync（SyncRun 表）、quality（WarehouseQualityRun 表）。
    占位：dataset_build / metric_run / snapshot（Phase 3 实现，暂无对应记录表）。
    权限要求：warehouse.governance:V
    """
    VALID_RUN_TYPES = {"sync", "quality", "dataset_build", "metric_run", "snapshot"}
    if run_type is not None and run_type not in VALID_RUN_TYPES:
        raise HTTPException(400, detail=f"无效的 run_type: {run_type}，允许值: {', '.join(sorted(VALID_RUN_TYPES))}")

    results: list[dict] = []
    include = lambda t: run_type is None or run_type == t

    # 1. SyncRun
    if include("sync"):
        from app.datasources.models import SyncRun
        sync_q = select(SyncRun).order_by(SyncRun.started_at.desc()).limit(page_size * 2)
        if status:
            sync_q = sync_q.where(SyncRun.status == status)
        sync_rows = (await db.execute(sync_q)).scalars().all()
        for r in sync_rows:
            results.append({
                "run_type": "sync", "run_id": r.id, "status": r.status,
                "target_label": f"同步 #{r.datasource_id}",
                "started_at": r.started_at, "finished_at": r.finished_at,
                "duration": (r.finished_at - r.started_at).total_seconds() if r.started_at and r.finished_at else None,
                "error_summary": r.message[:200] if r.message else None,
                "source_link": "/datasource/sync-runs",
            })

    # 2. QualityRun
    if include("quality"):
        quality_q = select(WarehouseQualityRun).order_by(WarehouseQualityRun.started_at.desc()).limit(page_size * 2)
        if status:
            quality_q = quality_q.where(WarehouseQualityRun.status == status)
        quality_rows = (await db.execute(quality_q)).scalars().all()
        for r in quality_rows:
            results.append({
                "run_type": "quality", "run_id": r.id, "status": r.status,
                "target_label": f"质量检查 #{r.rule_id}",
                "started_at": r.started_at, "finished_at": r.finished_at,
                "duration": (r.finished_at - r.started_at).total_seconds() if r.started_at and r.finished_at else None,
                "error_summary": r.message[:200] if r.message else None,
                "source_link": "/warehouse/quality",
            })

    # 3-5: dataset_build / metric_run / snapshot
    # Phase 3 实现：暂无对应记录表，不产生聚合数据。
    # 当 run_type 指定为这三种时，返回空列表而非 500。

    # 按时间排序 + 分页
    results.sort(key=lambda x: x.get("started_at") or "", reverse=True)
    offset = (page - 1) * page_size
    paged = results[offset:offset + page_size]

    return [WarehouseRunSummaryOut(**r) for r in paged]


# Q0605: 告警规则 CRUD

@router.get(
    "/alert-rules",
    summary="告警规则列表",
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def list_alert_rules(db: AsyncSession = Depends(get_session)):
    q = select(WarehouseAlertRule).order_by(WarehouseAlertRule.created_at.desc())
    return (await db.execute(q)).scalars().all()


@router.post(
    "/alert-rules",
    summary="创建告警规则",
    response_model=WarehouseAlertRuleOut,
    status_code=201,
    dependencies=[Depends(require_op("warehouse.governance", "C"))],
)
async def create_alert_rule(payload: WarehouseAlertRuleIn, db: AsyncSession = Depends(get_session)):
    """创建告警规则（Q0605 占位：只保存规则，不发送通知）。"""
    _validate_alert_type(payload.alert_type)
    _validate_alert_severity(payload.severity)
    rule = WarehouseAlertRule(**payload.model_dump())
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return rule


@router.delete(
    "/alert-rules/{rule_id}",
    summary="删除告警规则",
    status_code=204,
    dependencies=[Depends(require_op("warehouse.governance", "D"))],
)
async def delete_alert_rule(rule_id: int, db: AsyncSession = Depends(get_session)):
    rule = await db.get(WarehouseAlertRule, rule_id)
    if rule is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"告警规则不存在: {rule_id}")
    await db.delete(rule)
    await db.commit()


# ==================== R0103 标准化规则 CRUD ====================


def _validate_std_rule_type(value: str) -> None:
    if value not in STANDARDIZATION_RULE_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"无效的 rule_type: {value}，允许值: {', '.join(STANDARDIZATION_RULE_TYPES)}",
        )


# --- R0103: 规则列表 ---

@router.get(
    "/standardization-rules",
    summary="标准化规则列表",
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def list_std_rules(
    asset_type: str | None = Query(None),
    asset_code: str | None = Query(None),
    rule_type: str | None = Query(None),
    enabled: bool | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
):
    svc = get_standardization_rule_service(db)
    return await svc.list_rules(
        page=page, page_size=page_size,
        asset_type=asset_type, asset_code=asset_code,
        rule_type=rule_type, enabled=enabled,
    )


# --- R0103: 规则详情 ---

@router.get(
    "/standardization-rules/{rule_id}",
    summary="标准化规则详情",
    response_model=StandardizationRuleOut,
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def get_std_rule(rule_id: int, db: AsyncSession = Depends(get_session)):
    svc = get_standardization_rule_service(db)
    rule = await svc.get_rule(rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"标准化规则不存在: {rule_id}")
    return rule


# --- R0103: 创建规则 ---

@router.post(
    "/standardization-rules",
    summary="创建标准化规则",
    response_model=StandardizationRuleOut,
    status_code=201,
    dependencies=[Depends(require_op("warehouse.modeling", "C"))],
)
async def create_std_rule(
    payload: StandardizationRuleIn,
    db: AsyncSession = Depends(get_session),
):
    _validate_std_rule_type(payload.rule_type)
    svc = get_standardization_rule_service(db)
    return await svc.create_rule(payload.model_dump())


# --- R0103: 更新规则 ---

@router.patch(
    "/standardization-rules/{rule_id}",
    summary="更新标准化规则",
    response_model=StandardizationRuleOut,
    dependencies=[Depends(require_op("warehouse.modeling", "U"))],
)
async def update_std_rule(
    rule_id: int,
    payload: StandardizationRuleUpdateIn,
    db: AsyncSession = Depends(get_session),
):
    svc = get_standardization_rule_service(db)
    rule = await svc.update_rule(rule_id, payload.model_dump(exclude_unset=True))
    if rule is None:
        raise HTTPException(status_code=404, detail=f"标准化规则不存在: {rule_id}")
    return rule


# --- R0103: 启用 ---

@router.post(
    "/standardization-rules/{rule_id}/enable",
    summary="启用标准化规则",
    response_model=StandardizationRuleOut,
    dependencies=[Depends(require_op("warehouse.modeling", "U"))],
)
async def enable_std_rule(rule_id: int, db: AsyncSession = Depends(get_session)):
    svc = get_standardization_rule_service(db)
    rule = await svc.set_enabled(rule_id, True)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"标准化规则不存在: {rule_id}")
    return rule


# --- R0103: 禁用 ---

@router.post(
    "/standardization-rules/{rule_id}/disable",
    summary="禁用标准化规则",
    response_model=StandardizationRuleOut,
    dependencies=[Depends(require_op("warehouse.modeling", "U"))],
)
async def disable_std_rule(rule_id: int, db: AsyncSession = Depends(get_session)):
    svc = get_standardization_rule_service(db)
    rule = await svc.set_enabled(rule_id, False)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"标准化规则不存在: {rule_id}")
    return rule


# --- R0103: 删除 ---

@router.delete(
    "/standardization-rules/{rule_id}",
    summary="删除标准化规则",
    status_code=204,
    dependencies=[Depends(require_op("warehouse.modeling", "D"))],
)
async def delete_std_rule(rule_id: int, db: AsyncSession = Depends(get_session)):
    svc = get_standardization_rule_service(db)
    ok = await svc.delete_rule(rule_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"标准化规则不存在: {rule_id}")
    return None


# ==================== R0106 标准化模板 CRUD ====================


@router.get(
    "/standardization-templates",
    summary="模板列表",
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def list_templates(
    business_object: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
):
    svc = get_standardization_template_service(db)
    return await svc.list_templates(page=page, page_size=page_size, business_object=business_object)


@router.get(
    "/standardization-templates/{template_id}",
    summary="模板详情",
    response_model=StandardizationTemplateOut,
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def get_template(template_id: int, db: AsyncSession = Depends(get_session)):
    svc = get_standardization_template_service(db)
    tpl = await svc.get_template(template_id)
    if tpl is None:
        raise HTTPException(status_code=404, detail=f"模板不存在: {template_id}")
    return tpl


@router.post(
    "/standardization-templates",
    summary="创建模板",
    response_model=StandardizationTemplateOut,
    status_code=201,
    dependencies=[Depends(require_op("warehouse.modeling", "C"))],
)
async def create_template(
    payload: StandardizationTemplateIn,
    db: AsyncSession = Depends(get_session),
):
    svc = get_standardization_template_service(db)
    return await svc.create_template(payload.model_dump())


@router.patch(
    "/standardization-templates/{template_id}",
    summary="更新模板",
    response_model=StandardizationTemplateOut,
    dependencies=[Depends(require_op("warehouse.modeling", "U"))],
)
async def update_template(
    template_id: int,
    payload: StandardizationTemplateUpdateIn,
    db: AsyncSession = Depends(get_session),
):
    svc = get_standardization_template_service(db)
    tpl = await svc.update_template(template_id, payload.model_dump(exclude_unset=True))
    if tpl is None:
        raise HTTPException(status_code=404, detail=f"模板不存在: {template_id}")
    return tpl


@router.delete(
    "/standardization-templates/{template_id}",
    summary="删除模板",
    status_code=204,
    dependencies=[Depends(require_op("warehouse.modeling", "D"))],
)
async def delete_template(template_id: int, db: AsyncSession = Depends(get_session)):
    svc = get_standardization_template_service(db)
    ok = await svc.delete_template(template_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"模板不存在: {template_id}")
    return None


@router.post(
    "/standardization-templates/{template_id}/load",
    summary="加载模板到表",
    status_code=200,
    dependencies=[Depends(require_op("warehouse.modeling", "U"))],
)
async def load_template(
    template_id: int,
    payload: TemplateLoadRequest,
    db: AsyncSession = Depends(get_session),
):
    svc = get_standardization_template_service(db)
    result = await svc.load_template_to_asset(
        template_id, payload.asset_code, payload.asset_type, payload.on_conflict,
    )
    if result is None:
        raise HTTPException(status_code=404, detail=f"模板不存在: {template_id}")
    return result


# ==================== R0107 标准化预览 ====================


@router.post(
    "/standardization-rules/preview",
    summary="预览标准化结果",
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def preview_standardization(
    payload: PreviewRequest,
    db: AsyncSession = Depends(get_session),
):
    """对 ODS 数据采样并预览标准化结果。

    支持两种方式传入规则：
    - rule_ids: 已保存的规则 ID（从 DB 加载）
    - inline_rules: 未保存的规则配置（保存前预览）
    两种方式可同时使用，inline_rules 会排在已保存规则之后执行。
    """
    svc = get_standardization_rule_service(db)
    rules = []

    # 加载已保存的规则
    for rid in payload.rule_ids:
        r = await svc.get_rule(rid)
        if r:
            if r.asset_code != payload.asset_code:
                raise HTTPException(status_code=400, detail="预览规则不属于当前来源表")
            rules.append({
                "rule_type": r.rule_type,
                "source_field": r.source_field,
                "target_field": r.target_field,
                "rule_config": r.rule_config,
                "display_order": r.display_order,
            })

    # 追加 inline 规则
    for ir in payload.inline_rules:
        rules.append({
            "rule_type": ir.rule_type,
            "source_field": ir.source_field,
            "target_field": ir.target_field,
            "rule_config": ir.rule_config,
            "display_order": ir.display_order,
        })

    if not rules:
        raise HTTPException(status_code=400, detail="至少提供一条规则（rule_ids 或 inline_rules）")

    preview_result = await svc.preview(
        asset_code=payload.asset_code,
        rules=rules,
        sample_size=payload.sample_size,
    )
    if preview_result is None:
        raise HTTPException(status_code=404, detail=f"ODS 表不存在: {payload.asset_code}")

    if "error" in preview_result:
        raise HTTPException(status_code=400, detail=preview_result["error"])

    return preview_result


# ==================== R0108 DWD 视图生成 ====================


@router.post(
    "/standardization-rules/generate-dwd-view",
    summary="发布为 DWD 视图",
    response_model=DwdViewGenerateOut,
    status_code=201,
    dependencies=[Depends(require_op("warehouse.modeling", "C"))],
)
async def generate_dwd_view(
    payload: DwdViewGenerateRequest,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
):
    """基于 ODS 表的标准化规则生成 DWD 逻辑视图（DataSet）。

    - 首次生成创建新 DataSet（warehouse_layer=DWD）
    - 重复生成更新已有 DataSet，版本号 +1
    - 输出字段和 SQL 视图定义自动刷新
    """
    svc = get_standardization_rule_service(db)
    result = await svc.generate_dwd_view(
        asset_code=payload.asset_code,
        asset_type=payload.asset_type,
        owner_user_id=user.id if user else None,
        owner_name=user.username if user else None,
    )
    if result is None:
        raise HTTPException(
            status_code=400,
            detail=f"ODS 表 {payload.asset_code} 没有启用的标准化规则，无法生成 DWD 视图",
        )
    if isinstance(result, dict) and "error" in result:
        raise HTTPException(status_code=400, detail=result.get("detail", str(result)))
    return result


# ==================== R01 全量执行 ODS→DWD ====================


class ExecuteFullRequest(BaseModel):
    model_config = {"extra": "forbid"}
    asset_code: str = Field(..., description="ODS 来源表名")
    target_table: str | None = Field(None, description="DWD 目标表名（可选，默认自动推导）")
    wage_mode: str | None = Field(None, description="本次执行覆盖模式；不传时读取持久化 rollout")
    wage_component_percent: int | None = Field(None, ge=0, le=100, description="本次执行覆盖的 Component 灰度比例")
    cost_center_period: str | None = Field(None, pattern=r"^\d{6}$", description="成本中心映射期间 YYYYMM")


@router.post(
    "/standardization-rules/execute",
    summary="全量执行 ODS→DWD 标准化",
    status_code=201,
    dependencies=[Depends(require_op("warehouse.modeling", "U"))],
)
async def execute_standardization(
    payload: ExecuteFullRequest,
    db: AsyncSession = Depends(get_session),
):
    """对 ODS 表全量执行所有已启用的标准化规则，写入 DWD 目标表。

    - 读取 ODS 全部数据 → 逐规则转换 → 写入目标表
    - 目标表已存在时 DROP + CREATE 重建
    - 自动注册到数据资产目录（warehouse_layer=DWD）
    - 返回成功/失败行数和错误明细

    权限要求：warehouse.modeling:U
    """
    svc = get_standardization_rule_service(db)
    if payload.wage_mode is not None and payload.wage_mode not in {"shadow", "gray", "rollback"}:
        raise HTTPException(status_code=422, detail="wage_mode 仅支持 shadow/gray/rollback")
    result = await svc.execute_full(
        asset_code=payload.asset_code,
        target_table=payload.target_table,
        wage_mode=payload.wage_mode,
        wage_component_percent=payload.wage_component_percent,
        cost_center_period=payload.cost_center_period,
    )
    if "error" in result:
        code_map = {"no_rules": 400, "empty": 200, "read_failed": 500, "transform_failed": 500, "transform_blocked": 422, "review_required": 409, "invalid_source": 400, "invalid_target": 400, "write_failed": 500}
        status = code_map.get(result["error"], 500)
        detail = result.get("detail", str(result))
        if result.get("block_code"):
            detail = {"message": detail, "code": result["block_code"]}
        raise HTTPException(status_code=status, detail=detail)
    return result


# ==================== Z0104 ODS→DWD 自动化配置 CRUD ====================


async def _detect_ods_config(ods_table_name: str, db: AsyncSession) -> dict:
    """根据数据源唯一策略解析ODS→DWD有效更新契约。"""
    from app.data.models import RegisteredTable
    from app.datasources.models import DataSource
    from app.datasources.policy import resolve_policy
    from app.datasources.sync_service import _get_pk_columns

    metadata_keys = await _get_pk_columns(ods_table_name, db)
    source = await db.scalar(select(DataSource).where(DataSource.table_name == ods_table_name))
    asset = await db.scalar(select(RegisteredTable).where(RegisteredTable.table_name == ods_table_name))
    is_period = bool(asset and asset.is_period)
    try:
        policy = resolve_policy(
            ingestion_mode=getattr(source, "ingestion_mode", None) if source else None,
            sync_semantics=getattr(source, "sync_semantics", None) if source else None,
            write_strategy=getattr(source, "write_strategy", None) if source else None,
            missing_row_strategy=getattr(source, "missing_row_strategy", None) if source else None,
            business_key_fields=metadata_keys or (getattr(source, "business_key_fields", None) if source else None),
            is_period=is_period,
        )
    except ValueError as exc:
        raise ValueError(f"ODS入仓策略无效: {exc}") from exc

    return {
        "ingestion_mode": policy.mode,
        "effective_ingestion_mode": policy.mode,
        "period_field": asset.period_col if is_period else None,
        "ods_sync_semantics": policy.sync_semantics,
        "dwd_write_strategy": policy.write_strategy,
        "missing_row_strategy": policy.missing_row_strategy,
        "business_key_fields": list(policy.business_key_fields or metadata_keys),
    }


@router.get(
    "/ods-dwd-automation-configs/{ods_table_name}/detect-semantics",
    summary="自动识别 ODS 表的同步语义",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def detect_ods_sync_semantics(
    ods_table_name: str,
    db: AsyncSession = Depends(get_session),
):
    """返回自动识别的 ODS 同步语义、DWD 写入策略、业务主键和缺失行处理策略。"""
    result = await _detect_ods_config(ods_table_name, db)
    result["ods_table_name"] = ods_table_name
    return result


def _has_business_key_drift(config, detected: dict) -> bool:
    if config.dwd_write_strategy != "incremental_upsert":
        return False
    normalize_keys = lambda values: [str(value).strip() for value in (values or [])]
    return normalize_keys(config.business_key_fields) != normalize_keys(detected.get("business_key_fields"))


async def _apply_effective_automation_policy(config, ods_table_name: str, db: AsyncSession) -> None:
    detected = await _detect_ods_config(ods_table_name, db)
    detected_keys = list(detected.get("business_key_fields") or [])
    drift_reasons = []
    if _has_business_key_drift(config, detected):
        drift_reasons.append("自动化配置业务主键与 ODS 元数据不一致")
    if config.update_mode == "cleaning_rule" and not config.standardization_rule_ids:
        drift_reasons.append("清洗规则模式未绑定规则")
    if detected.get("effective_ingestion_mode") == "period_full_snapshot" and config.missing_row_strategy != "hard_delete":
        drift_reasons.append("按期间快照必须使用当前期间硬删除")
    config.effective_business_key_fields = detected_keys
    config.effective_ingestion_mode = detected.get("effective_ingestion_mode")
    config.period_field = detected.get("period_field")
    config.configuration_drift = bool(drift_reasons)
    config.drift_reasons = drift_reasons
    config.effective_strategy = f"{config.effective_ingestion_mode}+{config.dwd_write_strategy}"

@router.get(
    "/ods-dwd-automation-configs/{ods_table_name}",
    summary="获取 ODS 表的自动化配置",
    response_model=OdsDwdAutomationConfigOut,
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def get_ods_dwd_automation_config(
    ods_table_name: str,
    db: AsyncSession = Depends(get_session),
):
    """获取指定 ODS 表的 ODS→DWD 自动化配置。"""
    from app.warehouse.models import OdsDwdAutomationConfig
    result = await db.execute(
        select(OdsDwdAutomationConfig).where(OdsDwdAutomationConfig.ods_table_name == ods_table_name)
    )
    config = result.scalar_one_or_none()
    if config is None:
        raise HTTPException(status_code=404, detail=f"ODS 表 {ods_table_name} 尚未配置自动化")
    await _apply_effective_automation_policy(config, ods_table_name, db)
    return config


@router.get(
    "/ods-dwd-automation-configs",
    summary="列出所有 ODS→DWD 自动化配置",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def list_ods_dwd_automation_configs(
    update_mode: str | None = Query(None, description="更新模式过滤"),
    db: AsyncSession = Depends(get_session),
):
    """列出所有 ODS→DWD 自动化配置，支持按模式筛选。返回带中文表名。"""
    from app.warehouse.models import OdsDwdAutomationConfig
    from app.data.models import RegisteredTable

    stmt = select(OdsDwdAutomationConfig)
    if update_mode:
        stmt = stmt.where(OdsDwdAutomationConfig.update_mode == update_mode)
    stmt = stmt.order_by(OdsDwdAutomationConfig.updated_at.desc())
    result = await db.execute(stmt)
    configs = result.scalars().all()

    # 批量查询中文表名
    table_names = [c.ods_table_name for c in configs] + [c.target_dwd_table_name for c in configs if c.target_dwd_table_name]
    label_rows = (await db.execute(
        select(RegisteredTable.table_name, RegisteredTable.table_label)
        .where(RegisteredTable.table_name.in_(table_names))
    )).all()
    label_map = {r[0]: r[1] for r in label_rows}

    out = []
    for c in configs:
        await _apply_effective_automation_policy(c, c.ods_table_name, db)
        d = OdsDwdAutomationConfigOut.model_validate(c).model_dump()
        if c.effective_ingestion_mode:
            d["default_strategy"] = f"{c.effective_ingestion_mode}+{c.dwd_write_strategy}"
        d["ods_table_label"] = label_map.get(c.ods_table_name, c.ods_table_name)
        d["dwd_table_label"] = label_map.get(c.target_dwd_table_name, c.target_dwd_table_name or "-")
        out.append(d)

    return out


@router.post(
    "/ods-dwd-automation-configs",
    summary="创建 ODS→DWD 自动化配置",
    response_model=OdsDwdAutomationConfigOut,
    status_code=201,
    dependencies=[Depends(require_op("warehouse.assets", "U"))],
)
async def create_ods_dwd_automation_config(
    payload: OdsDwdAutomationConfigCreate,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
):
    """为 ODS 表创建自动化配置。

    校验规则：
    - cleaning_rule 模式必须绑定规则集 → 422
    - passthrough 模式必须绑定目标 DWD 资产 → 422
    - incremental_upsert 必须配置 business_key_fields → 422
    - full_snapshot 必须配置 missing_row_strategy → 422
    - 同一 ODS 表重复配置 → 409
    """
    from app.core.config import settings
    from app.warehouse.models import OdsDwdAutomationConfig

    if not settings.WAREHOUSE_FEATURE_ODS_DWD_AUTOMATION:
        raise HTTPException(status_code=403, detail="ODS→DWD 自动化功能未启用")

    # 去重检查
    existing = await db.execute(
        select(OdsDwdAutomationConfig).where(OdsDwdAutomationConfig.ods_table_name == payload.ods_table_name)
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"ODS 表 {payload.ods_table_name} 已存在自动化配置")

    # cleaning_rule 模式：检查 ODS 表是否已有启用的清洗规则
    if payload.update_mode == "cleaning_rule":
        from app.warehouse.models import StandardizationRule
        rule_count = await db.execute(
            select(func.count()).select_from(StandardizationRule).where(
                StandardizationRule.asset_code == payload.ods_table_name,
                StandardizationRule.enabled.is_(True),
            )
        )
        if (rule_count.scalar() or 0) == 0:
            raise HTTPException(status_code=422, detail="该 ODS 表尚未配置清洗规则，请先在配方构建器中添加规则")

    # passthrough 模式校验
    if payload.update_mode == "passthrough" and not payload.target_dwd_table_name:
        raise HTTPException(status_code=422, detail="passthrough 模式必须指定目标 DWD 表名/视图名")

    # incremental_upsert 必须配置业务主键
    if payload.dwd_write_strategy == "incremental_upsert" and not payload.business_key_fields:
        raise HTTPException(status_code=422, detail="incremental_upsert 写入策略必须配置业务主键字段")

    # full_snapshot 必须配置缺失行策略
    if payload.ods_sync_semantics == "full_snapshot" and not payload.missing_row_strategy:
        raise HTTPException(status_code=422, detail="full_snapshot 同步语义必须配置缺失行处理策略")

    # 自动识别仅补充未填字段，不覆盖用户显式设置的值
    detected = await _detect_ods_config(payload.ods_table_name, db)

    config = OdsDwdAutomationConfig(
        ods_table_name=payload.ods_table_name,
        target_dwd_asset_id=payload.target_dwd_asset_id,
        target_dwd_table_name=payload.target_dwd_table_name,
        update_mode=payload.update_mode,
        ods_sync_semantics=payload.ods_sync_semantics,
        dwd_write_strategy=payload.dwd_write_strategy,
        business_key_fields=payload.business_key_fields or detected.get("business_key_fields"),
        missing_row_strategy=payload.missing_row_strategy,
        standardization_rule_set_id=payload.standardization_rule_set_id,
        standardization_rule_ids=payload.standardization_rule_ids,
        trigger_strategy="on_sync_success",
        enabled=payload.enabled,
        created_by=user.login_name if user else None,
    )
    db.add(config)
    await db.commit()
    await db.refresh(config)
    await _publish_config_changed(payload.ods_table_name, "created")
    return config


@router.put(
    "/ods-dwd-automation-configs/{ods_table_name}",
    summary="更新 ODS→DWD 自动化配置",
    response_model=OdsDwdAutomationConfigOut,
    dependencies=[Depends(require_op("warehouse.assets", "U"))],
)
async def update_ods_dwd_automation_config(
    ods_table_name: str,
    payload: OdsDwdAutomationConfigUpdate,
    db: AsyncSession = Depends(get_session),
):
    """更新 ODS 表的自动化配置。"""
    from app.warehouse.models import OdsDwdAutomationConfig

    result = await db.execute(
        select(OdsDwdAutomationConfig).where(OdsDwdAutomationConfig.ods_table_name == ods_table_name)
    )
    config = result.scalar_one_or_none()
    if config is None:
        raise HTTPException(status_code=404, detail=f"ODS 表 {ods_table_name} 尚未配置自动化")

    update_data = payload.model_dump(exclude_unset=True)

    # 自动检测仅补充未显式设置的字段，不覆盖用户输入
    detected = await _detect_ods_config(ods_table_name, db)
    if "business_key_fields" not in update_data:
        update_data["business_key_fields"] = detected.get("business_key_fields")

    # 计算合并后的值
    merged_mode = update_data.get("update_mode", config.update_mode)
    merged_dwd = update_data.get("dwd_write_strategy", config.dwd_write_strategy)
    merged_sync = update_data.get("ods_sync_semantics", config.ods_sync_semantics)
    merged_biz_keys = update_data.get("business_key_fields", config.business_key_fields)
    merged_target = update_data.get("target_dwd_table_name", config.target_dwd_table_name)

    # cleaning_rule 模式：检查 ODS 表是否已有启用的清洗规则
    if merged_mode == "cleaning_rule":
        from app.warehouse.models import StandardizationRule
        rule_count = await db.execute(
            select(func.count()).select_from(StandardizationRule).where(
                StandardizationRule.asset_code == ods_table_name,
                StandardizationRule.enabled.is_(True),
            )
        )
        if (rule_count.scalar() or 0) == 0:
            raise HTTPException(status_code=422, detail="该 ODS 表尚未配置清洗规则，请先在配方构建器中添加规则")

    # passthrough 模式必须绑定目标 DWD 资产
    if merged_mode == "passthrough" and not merged_target:
        raise HTTPException(status_code=422, detail="passthrough 模式必须指定目标 DWD 表名/视图名")

    # incremental_upsert 必须配置业务主键
    if merged_dwd == "incremental_upsert" and not merged_biz_keys:
        raise HTTPException(status_code=422, detail="incremental_upsert 写入策略必须配置业务主键字段")

    # full_snapshot 必须配置缺失行策略
    missing_merged = update_data.get("missing_row_strategy", config.missing_row_strategy)
    if merged_sync == "full_snapshot" and not missing_merged:
        raise HTTPException(status_code=422, detail="full_snapshot 同步语义必须配置缺失行处理策略")

    if update_data.get("enabled") is True:
        detected_keys = list(detected.get("business_key_fields") or [])
        if list(merged_biz_keys or []) != detected_keys:
            raise HTTPException(status_code=422, detail="配置业务主键与 ODS 元数据不一致，请按 ODS 主键修正后再启用")
        if detected.get("effective_ingestion_mode") == "period_full_snapshot" and missing_merged != "hard_delete":
            raise HTTPException(status_code=422, detail="按期间全量快照必须使用 hard_delete")

    for key, value in update_data.items():
        setattr(config, key, value)

    await db.commit()
    await db.refresh(config)
    await _publish_config_changed(ods_table_name, "updated")
    return config


@router.delete(
    "/ods-dwd-automation-configs/{ods_table_name}",
    summary="删除 ODS→DWD 自动化配置",
    status_code=204,
    dependencies=[Depends(require_op("warehouse.assets", "D"))],
)
async def delete_ods_dwd_automation_config(
    ods_table_name: str,
    db: AsyncSession = Depends(get_session),
):
    """删除 ODS 表的自动化配置。"""
    from app.warehouse.models import OdsDwdAutomationConfig

    result = await db.execute(
        select(OdsDwdAutomationConfig).where(OdsDwdAutomationConfig.ods_table_name == ods_table_name)
    )
    config = result.scalar_one_or_none()
    if config is None:
        raise HTTPException(status_code=404, detail=f"ODS 表 {ods_table_name} 尚未配置自动化")

    await db.delete(config)
    await db.commit()
    await _publish_config_changed(ods_table_name, "deleted")
    return None


# ==================== Z0107 ODS→DWD 自动化执行审计 ====================

ODS_DWD_AUTOMATION_TRIGGERS = (
    "datasource_sync_completed",
    "ods_table_data_changed",
    "ods_table_metadata_changed",
    "standardization_rule_changed",
    "ods_dwd_automation_config_changed",
)

ODS_DWD_TRIGGER_LABELS: dict[str, str] = {
    "datasource_sync_completed": "数据源同步",
    "ods_table_data_changed": "ODS数据变更",
    "ods_table_metadata_changed": "ODS元数据变更",
    "standardization_rule_changed": "清洗规则变更",
    "ods_dwd_automation_config_changed": "自动化配置变更",
}


@router.get(
    "/ods-dwd-automation-executions/{ods_table_name}",
    summary="查询 ODS 表的自动执行记录",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def list_ods_dwd_automation_executions(
    ods_table_name: str,
    page_size: int = Query(5, ge=1, le=50, description="返回条数"),
    db: AsyncSession = Depends(get_session),
):
    """查询指定 ODS 表的 ODS→DWD 自动执行记录（最近 N 条）。"""
    from app.automation.models import AutomationExecution, AutomationActionExecution
    from sqlalchemy import text as sa_text

    result = await db.execute(
        select(AutomationExecution)
        .where(
            AutomationExecution.trigger_type.in_(ODS_DWD_AUTOMATION_TRIGGERS),
            AutomationExecution.event_payload["table_name"].cast(String) == ods_table_name,
        )
        .order_by(AutomationExecution.started_at.desc())
        .limit(page_size)
    )
    matching = result.scalars().all()

    # 批量加载 action 执行记录
    exec_ids = [e.id for e in matching]
    action_results: dict[int, list[dict]] = {}
    if exec_ids:
        action_rows = await db.execute(
            select(AutomationActionExecution)
            .where(AutomationActionExecution.execution_id.in_(exec_ids))
            .order_by(AutomationActionExecution.action_index)
        )
        for a in action_rows.scalars().all():
            action_results.setdefault(a.execution_id, []).append({
                "action_type": a.action_type,
                "status": a.status,
                "output": a.output_snapshot,
                "error": a.error_message,
                "started_at": a.started_at.isoformat() if a.started_at else None,
                "finished_at": a.finished_at.isoformat() if a.finished_at else None,
            })

    output: list[dict] = []
    for e in matching:
        p = e.event_payload or {}
        action_output = (action_results.get(e.id, [{}]) or [{}])[0].get("output") or {}
        output.append({
            "id": e.id,
            "rule_id": e.rule_id,
            "trigger_type": e.trigger_type,
            "trigger_label": ODS_DWD_TRIGGER_LABELS.get(e.trigger_type, e.trigger_type),
            "biz_type": e.biz_type,
            "biz_id": e.biz_id,
            "event_payload": p,
            "status": e.status,
            "mode": action_output.get("mode", ""),
            "rows": action_output.get("rows", 0),
            "error_message": e.error_message or action_output.get("detail", ""),
            "started_at": e.started_at.isoformat() if e.started_at else None,
            "finished_at": e.finished_at.isoformat() if e.finished_at else None,
            "actions": action_results.get(e.id, []),
        })

    return output


@router.get(
    "/ods-dwd-automation-executions",
    summary="列出所有 ODS→DWD 自动执行记录",
    dependencies=[Depends(require_op("warehouse.assets", "V"))],
)
async def list_all_ods_dwd_automation_executions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = Query(None, description="success/failed/running"),
    db: AsyncSession = Depends(get_session),
):
    """分页列出所有 ODS→DWD 自动化执行记录。"""
    from app.automation.models import AutomationExecution

    stmt = select(AutomationExecution).where(
        AutomationExecution.trigger_type.in_(ODS_DWD_AUTOMATION_TRIGGERS)
    )
    if status:
        stmt = stmt.where(AutomationExecution.status == status)
    stmt = stmt.order_by(AutomationExecution.started_at.desc())

    # 总数
    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await db.execute(count_stmt)).scalar() or 0

    # 分页
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    rows = (await db.execute(stmt)).scalars().all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": [
            {
                "id": e.id,
                "trigger_type": e.trigger_type,
                "status": e.status,
                "error_message": e.error_message,
                "started_at": e.started_at.isoformat() if e.started_at else None,
                "finished_at": e.finished_at.isoformat() if e.finished_at else None,
            }
            for e in rows
        ],
    }


# ==================== 手动触发 ODS→DWD 同步 ====================


class OdsDwdManualTriggerIn(BaseModel):
    model_config = {"extra": "forbid"}

    period_value: str | None = None


@router.post(
    "/ods-dwd-automation-configs/{ods_table_name}/trigger",
    summary="手动触发 ODS→DWD 同步",
    dependencies=[Depends(require_op("warehouse.assets", "U"))],
)
async def trigger_ods_dwd_sync(
    ods_table_name: str,
    payload: OdsDwdManualTriggerIn | None = None,
    db: AsyncSession = Depends(get_session),
):
    """立即触发一次 ODS→DWD 同步，与自动触发逻辑一致：有清洗规则→清洗，无→直通。"""
    from app.automation.events import AutomationEvent, publish_event
    from app.core.db import get_session_factory

    from app.warehouse.models import OdsDwdAutomationConfig
    existing = await db.scalar(select(OdsDwdAutomationConfig).where(OdsDwdAutomationConfig.ods_table_name == ods_table_name))
    if existing is None:
        raise HTTPException(status_code=404, detail=f"ODS 表 {ods_table_name} 尚未配置自动化")
    detected = await _detect_ods_config(ods_table_name, db)
    if _has_business_key_drift(existing, detected):
        raise HTTPException(status_code=422, detail="当前自动化配置与 ODS 主键漂移，请先修正配置后触发")
    period_value = (payload.period_value if payload else None)
    if detected.get("effective_ingestion_mode") == "period_full_snapshot":
        period_value = str(period_value or "").strip().replace("-", "")
        if len(period_value) != 6 or not period_value.isdigit() or not 1 <= int(period_value[4:]) <= 12:
            raise HTTPException(status_code=422, detail="按期间快照的手动触发必须提供有效期间，格式为 YYYYMM 或 YYYY-MM")

    if detected.get("effective_ingestion_mode") == "period_full_snapshot" and existing.missing_row_strategy != "hard_delete":
        raise HTTPException(status_code=422, detail="按期间快照配置未启用 hard_delete，禁止触发")

    async with get_session_factory()() as new_db:
        await publish_event(
            AutomationEvent(
                trigger_type="ods_table_data_changed",
                biz_type="ods_table",
                biz_id=ods_table_name,
                payload={
                    "trigger_type": "ods_table_data_changed",
                    "table_name": ods_table_name,
                    "period_value": period_value,
                    "source": "manual_trigger",
                    "change_type": "manual_trigger",
                    "affected_row_count": 0,
                    "changed_by": "user",
                    "changed_at": "",
                },
            ),
            new_db,
        )

    return {"ok": True, "message": f"已触发 {ods_table_name} 的 ODS→DWD 同步"}


# ==================== R0202 数据集物化构建 ====================


@router.post(
    "/datasets/{dataset_id}/build",
    summary="构建/物化数据集",
    status_code=202,
    dependencies=[Depends(require_op("warehouse.modeling", "U"))],
)
async def build_dataset(
    dataset_id: int,
    db: AsyncSession = Depends(get_session),
):
    """将 virtual DataSet 物化为物理表。

    当前版本尚未实现数据集物化：数据集按虚拟视图方式在线执行，
    报表执行不依赖物化表。调用方会收到明确的 501，而不是 500。
    """
    raise HTTPException(
        status.HTTP_501_NOT_IMPLEMENTED,
        detail="数据集物化构建尚未实现：当前数据集以虚拟视图在线执行，无需构建物理表",
    )


# ==================== R0204 刷新策略 ====================


@router.get(
    "/datasets/{dataset_id}/refresh-strategy",
    summary="获取数据集刷新策略",
    response_model=RefreshStrategyOut,
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def get_refresh_strategy(dataset_id: int, db: AsyncSession = Depends(get_session)):
    """获取数据集的 build_mode 和 refresh_strategy。"""
    from app.datasets.models import DataSet
    ds = await db.get(DataSet, dataset_id)
    if ds is None:
        raise HTTPException(status_code=404, detail=f"数据集不存在: {dataset_id}")
    return RefreshStrategyOut(
        dataset_id=ds.id,
        refresh_strategy=getattr(ds, "refresh_strategy", "manual") or "manual",
        build_mode=getattr(ds, "build_mode", "virtual") or "virtual",
    )


@router.patch(
    "/datasets/{dataset_id}/refresh-strategy",
    summary="更新数据集刷新策略",
    response_model=RefreshStrategyOut,
    dependencies=[Depends(require_op("warehouse.modeling", "U"))],
)
async def update_refresh_strategy(
    dataset_id: int,
    payload: RefreshStrategyUpdateIn,
    db: AsyncSession = Depends(get_session),
):
    from app.datasets.models import DataSet
    from app.warehouse.schemas import REFRESH_STRATEGIES

    if payload.refresh_strategy not in REFRESH_STRATEGIES:
        raise HTTPException(status_code=400, detail=f"无效策略: {payload.refresh_strategy}，允许: {', '.join(REFRESH_STRATEGIES)}")

    ds = await db.get(DataSet, dataset_id)
    if ds is None:
        raise HTTPException(status_code=404, detail=f"数据集不存在: {dataset_id}")
    ds.refresh_strategy = payload.refresh_strategy
    await db.commit()
    await db.refresh(ds)
    return RefreshStrategyOut(
        dataset_id=ds.id,
        refresh_strategy=ds.refresh_strategy,
        build_mode=getattr(ds, "build_mode", "virtual") or "virtual",
    )


# ==================== R0302 指标计算 ====================


@router.post(
    "/metrics/{metric_id}/compute",
    summary="触发指标计算",
    response_model=MetricComputeOut,
    status_code=201,
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def compute_metric(
    metric_id: int,
    payload: MetricComputeIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """触发单次指标计算，同步返回结果。

    已归档指标不可计算（400）。
    权限要求：warehouse.metrics:U
    """
    svc = get_metric_compute_service(db)
    result = await svc.compute_metric(metric_id, payload.period, user.id)
    if "error" in result:
        code_map = {"not_found": 404, "bad_request": 400}
        raise HTTPException(status_code=code_map.get(result["error"], 500), detail=result["detail"])
    await db.commit()
    return result


@router.post(
    "/metrics/{metric_id}/recalc",
    summary="重算指标",
    response_model=MetricComputeOut,
    status_code=201,
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def recalc_metric(
    metric_id: int,
    payload: MetricRecalcIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """重算指标，覆盖同周期已有结果。

    权限要求：warehouse.metrics:U
    """
    svc = get_metric_compute_service(db)
    result = await svc.recalc_metric(metric_id, payload.period, user.id)
    if "error" in result:
        code_map = {"not_found": 404, "bad_request": 400}
        raise HTTPException(status_code=code_map.get(result["error"], 500), detail=result["detail"])
    await db.commit()
    return result


@router.get(
    "/metrics/{metric_id}/results",
    summary="指标计算结果历史",
    response_model=MetricResultsPaginatedOut,
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def list_metric_results(
    metric_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
):
    """查询指标计算结果列表（按周期倒序）。

    指标不存在时返回 404。
    权限要求：warehouse.metrics:V
    """
    from app.datasets.models import WarehouseMetric
    m = await db.get(WarehouseMetric, metric_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"指标不存在: {metric_id}")

    svc = get_metric_compute_service(db)
    return await svc.list_results(metric_id, page=page, page_size=page_size)


@router.get(
    "/metrics/{metric_id}/runs",
    summary="指标运行记录",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def list_metric_runs(
    metric_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
):
    """查询指标计算运行记录（按时间倒序）。

    指标不存在时返回 404。
    权限要求：warehouse.metrics:V
    """
    from app.datasets.models import WarehouseMetric
    m = await db.get(WarehouseMetric, metric_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"指标不存在: {metric_id}")

    svc = get_metric_compute_service(db)
    return await svc.list_runs(metric_id, page=page, page_size=page_size)


# ==================== R0305 维度定义 CRUD ====================


@router.get(
    "/dimensions",
    summary="维度列表",
    response_model=list[DimensionOut],
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def list_dimensions(db: AsyncSession = Depends(get_session)):
    """获取所有维度的平铺列表。

    权限要求：warehouse.modeling:V
    """
    svc = get_dimension_service(db)
    return await svc.list_dimensions()


@router.get(
    "/dimensions/tree",
    summary="维度层级树",
    response_model=list[DimensionTreeNode],
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def get_dimension_tree(db: AsyncSession = Depends(get_session)):
    """获取维度的层级树结构。

    权限要求：warehouse.modeling:V
    """
    svc = get_dimension_service(db)
    return await svc.get_tree()


@router.get(
    "/dimensions/{dim_id}",
    summary="维度详情",
    response_model=DimensionOut,
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def get_dimension(dim_id: int, db: AsyncSession = Depends(get_session)):
    svc = get_dimension_service(db)
    result = await svc.get_dimension(dim_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"维度不存在: {dim_id}")
    return result


@router.post(
    "/dimensions",
    summary="创建维度",
    response_model=DimensionOut,
    status_code=201,
    dependencies=[Depends(require_op("warehouse.modeling", "C"))],
)
async def create_dimension(payload: DimensionCreateIn, db: AsyncSession = Depends(get_session)):
    """创建维度（dimension_code 唯一；parent_id 校验循环引用）。

    权限要求：warehouse.modeling:C
    """
    svc = get_dimension_service(db)
    try:
        result = await svc.create_dimension(payload.model_dump())
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.patch(
    "/dimensions/{dim_id}",
    summary="更新维度",
    response_model=DimensionOut,
    dependencies=[Depends(require_op("warehouse.modeling", "U"))],
)
async def update_dimension(
    dim_id: int,
    payload: DimensionUpdateIn,
    db: AsyncSession = Depends(get_session),
):
    svc = get_dimension_service(db)
    try:
        d = await svc.update_dimension(dim_id, payload.model_dump(exclude_unset=True))
        if d is None:
            raise HTTPException(status_code=404, detail=f"维度不存在: {dim_id}")
        await db.commit()
        await db.refresh(d)
        return await svc.get_dimension(dim_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete(
    "/dimensions/{dim_id}",
    summary="删除维度",
    status_code=204,
    dependencies=[Depends(require_op("warehouse.modeling", "D"))],
)
async def delete_dimension(dim_id: int, db: AsyncSession = Depends(get_session)):
    """删除维度，子维度自动置为根节点。

    权限要求：warehouse.modeling:D
    """
    svc = get_dimension_service(db)
    ok = await svc.delete_dimension(dim_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"维度不存在: {dim_id}")
    await db.commit()
    return None


@router.get(
    "/dimensions/{dim_id}/impact",
    summary="维度删除影响分析",
    response_model=DimensionImpactOut,
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def get_dimension_impact(dim_id: int, db: AsyncSession = Depends(get_session)):
    svc = get_dimension_service(db)
    result = await svc.get_impact(dim_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"维度不存在: {dim_id}")
    return result


# ==================== R0308 DWS 聚合定义 CRUD ====================


def _validate_aggregation(value: str) -> None:
    if value not in DWS_AGGREGATIONS:
        raise HTTPException(400, detail=f"无效的 aggregation: {value}，允许值: {', '.join(DWS_AGGREGATIONS)}")


@router.get(
    "/dws-aggregates",
    summary="DWS 聚合定义列表",
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def list_dws_aggregates(
    metric_id: int | None = Query(None),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
):
    svc = get_dws_aggregate_service(db)
    return await svc.list_aggregates(metric_id=metric_id, status=status, page=page, page_size=page_size)


@router.get(
    "/dws-aggregates/{agg_id}",
    summary="DWS 聚合定义详情",
    response_model=DwsAggregateDefinitionOut,
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def get_dws_aggregate(agg_id: int, db: AsyncSession = Depends(get_session)):
    svc = get_dws_aggregate_service(db)
    result = await svc.get_aggregate(agg_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"聚合定义不存在: {agg_id}")
    return result


@router.post(
    "/dws-aggregates",
    summary="创建 DWS 聚合定义",
    response_model=DwsAggregateDefinitionOut,
    status_code=201,
    dependencies=[Depends(require_op("warehouse.modeling", "C"))],
)
async def create_dws_aggregate(
    payload: DwsAggregateDefinitionCreateIn,
    db: AsyncSession = Depends(get_session),
):
    svc = get_dws_aggregate_service(db)
    try:
        result = await svc.create_aggregate(payload.model_dump())
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.patch(
    "/dws-aggregates/{agg_id}",
    summary="更新 DWS 聚合定义",
    response_model=DwsAggregateDefinitionOut,
    dependencies=[Depends(require_op("warehouse.modeling", "U"))],
)
async def update_dws_aggregate(
    agg_id: int,
    payload: DwsAggregateDefinitionUpdateIn,
    db: AsyncSession = Depends(get_session),
):
    svc = get_dws_aggregate_service(db)
    data = payload.model_dump(exclude_unset=True)
    if "aggregation" in data:
        _validate_aggregation(data["aggregation"])
    try:
        result = await svc.update_aggregate(agg_id, data)
        if result is None:
            raise HTTPException(status_code=404, detail=f"聚合定义不存在: {agg_id}")
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete(
    "/dws-aggregates/{agg_id}",
    summary="删除 DWS 聚合定义",
    status_code=204,
    dependencies=[Depends(require_op("warehouse.modeling", "D"))],
)
async def delete_dws_aggregate(agg_id: int, db: AsyncSession = Depends(get_session)):
    svc = get_dws_aggregate_service(db)
    ok = await svc.delete_aggregate(agg_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"聚合定义不存在: {agg_id}")
    await db.commit()
    return None


@router.post(
    "/dws-aggregates/{agg_id}/publish",
    summary="发布 DWS 聚合定义",
    response_model=DwsAggregateDefinitionOut,
    dependencies=[Depends(require_op("warehouse.modeling", "U"))],
)
async def publish_dws_aggregate(agg_id: int, db: AsyncSession = Depends(get_session)):
    svc = get_dws_aggregate_service(db)
    try:
        result = await svc.publish_aggregate(agg_id)
        if result is None:
            raise HTTPException(status_code=404, detail=f"聚合定义不存在: {agg_id}")
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post(
    "/dws-aggregates/{agg_id}/archive",
    summary="归档 DWS 聚合定义",
    response_model=DwsAggregateDefinitionOut,
    dependencies=[Depends(require_op("warehouse.modeling", "U"))],
)
async def archive_dws_aggregate(agg_id: int, db: AsyncSession = Depends(get_session)):
    svc = get_dws_aggregate_service(db)
    try:
        result = await svc.archive_aggregate(agg_id)
        if result is None:
            raise HTTPException(status_code=404, detail=f"聚合定义不存在: {agg_id}")
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post(
    "/dws-aggregates/validate",
    summary="校验 DWS 聚合定义",
    dependencies=[Depends(require_op("warehouse.modeling", "C"))],
)
async def validate_dws_aggregate(
    payload: DwsAggregateDefinitionCreateIn,
    db: AsyncSession = Depends(get_session),
):
    """保存前校验聚合定义的合法性。

    权限要求：warehouse.modeling:C
    """
    svc = get_dws_aggregate_service(db)
    return await svc.validate_aggregate(payload.model_dump())


# ==================== R0310 DWS 视图生成 ====================


@router.post(
    "/dws-aggregates/{agg_id}/generate-view",
    summary="生成 DWS 逻辑视图",
    response_model=DwsViewGenerateOut,
    status_code=201,
    dependencies=[Depends(require_op("warehouse.modeling", "C"))],
)
async def generate_dws_view(
    agg_id: int,
    db: AsyncSession = Depends(get_session),
):
    """根据已发布的聚合定义生成 DWS 逻辑视图（DataSet 资产）。

    聚合定义不存在时返回 404。
    权限要求：warehouse.modeling:C
    """
    svc = get_dws_aggregate_service(db)
    try:
        result = await svc.generate_dws_view(agg_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if result is None:
        raise HTTPException(status_code=404, detail=f"聚合定义不存在: {agg_id}")
    await db.commit()
    return result


@router.post(
    "/dws-aggregates/{agg_id}/compute",
    summary="多度量 DWS 宽表计算",
    status_code=201,
    dependencies=[Depends(require_op("warehouse.modeling", "C"))],
)
async def compute_dws_wide_table(
    agg_id: int,
    body: MetricComputeIn,
    db: AsyncSession = Depends(get_session),
):
    """多度量 DWS 宽表计算：生成视图 → 查询 → 写入 metric_result_rows。

    measures 为空时返回 400（请使用单指标计算接口）。
    权限要求：warehouse.modeling:C
    """
    svc = get_dws_aggregate_service(db)
    try:
        result = await svc.compute_wide_table(agg_id, body.period)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if "error" in result:
        raise HTTPException(
            status_code=400 if result["error"] == "bad_request" else 404,
            detail=result["detail"],
        )
    await db.commit()
    return result


@router.get(
    "/dws-aggregates/{agg_id}/view-impact",
    summary="DWS 视图生成影响分析",
    dependencies=[Depends(require_op("warehouse.modeling", "V"))],
)
async def get_dws_view_impact(agg_id: int, db: AsyncSession = Depends(get_session)):
    """生成视图前的影响分析：依赖模型、警告信息、预计输出字段。

    权限要求：warehouse.modeling:V
    """
    svc = get_dws_aggregate_service(db)
    result = await svc.get_view_impact(agg_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"聚合定义不存在: {agg_id}")
    return result


# ==================== X05 指标自动化数仓开发 ====================

from app.warehouse.service.metric_automation import get_metric_automation_service


@router.get(
    "/metric-automation/diagnose/{metric_id}",
    summary="指标自动化诊断（X0502）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def metric_automation_diagnose(
    metric_id: int,
    db: AsyncSession = Depends(get_session),
):
    """诊断指标是否可自动化生成 DWS/ADS 草稿。

    返回 autamatable 标记 + errors/warnings/suggestions。
    不可自动化时会列出缺失维度、非法聚合、无权限字段或口径不完整原因。
    权限要求：warehouse.metrics:V
    """
    svc = get_metric_automation_service(db)
    return await svc.diagnose_metric(metric_id)


@router.post(
    "/metric-automation/dws-draft",
    summary="生成 DWS 草稿（X0503）",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def metric_automation_generate_dws_draft(
    payload: MetricAutomationDwsDraftIn,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """根据指标定义生成 DWS 聚合草稿。

    只生成草稿（status=draft），不直接发布生产资产。
    权限要求：warehouse.metrics:U
    """
    if not settings.WAREHOUSE_FEATURE_METRIC_AUTOMATION:
        raise HTTPException(status_code=403, detail="指标自动化 feature flag 未开启")
    svc = get_metric_automation_service(db)
    result = await svc.generate_dws_draft(payload.metric_id, payload.model_dump(exclude_unset=True))
    if result.get("status") == "failed":
        raise HTTPException(status_code=400, detail=result.get("error", "生成失败"))
    return result


@router.post(
    "/metric-automation/preview",
    summary="DWS/ADS 草稿预览与门禁（X0504/X0505）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def metric_automation_preview(
    payload: MetricAutomationViewPreviewIn,
    db: AsyncSession = Depends(get_session),
):
    """预览 DWS/ADS 草稿：SQL 摘要、质量门禁、小样本风险、数据样例。

    权限要求：warehouse.metrics:V
    """
    if not settings.WAREHOUSE_FEATURE_METRIC_AUTOMATION:
        raise HTTPException(status_code=403, detail="指标自动化 feature flag 未开启")
    svc = get_metric_automation_service(db)
    result = await svc.preview_draft(payload.draft_id, payload.draft_type, payload.sample_size)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.post(
    "/metric-automation/publish",
    summary="发布 DWS/ADS 草稿（X0506/X0508）",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def metric_automation_publish(
    payload: MetricAutomationPublishIn,
    request: Request,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """人工确认后发布 DWS/ADS 草稿为生产 View。

    发布前自动执行质量门禁和小样本风险检查，阻断项存在时拒绝发布。
    发布后写入血缘和审计。
    权限要求：warehouse.metrics:U
    """
    if not settings.WAREHOUSE_FEATURE_METRIC_AUTOMATION:
        raise HTTPException(status_code=403, detail="指标自动化 feature flag 未开启")
    if not payload.confirmed:
        raise HTTPException(status_code=400, detail="需要人工确认发布")
    svc = get_metric_automation_service(db, trace_id=request.headers.get("X-Trace-Id") if request else None)
    result = await svc.publish_draft(payload.draft_id, payload.draft_type, user.id)
    if result.get("status") == "failed":
        raise HTTPException(status_code=400, detail=result.get("error", "发布失败"))
    return result


@router.post(
    "/metric-automation/rollback",
    summary="回滚 DWS/ADS（X0506/X0508）",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def metric_automation_rollback(
    payload: MetricAutomationRollbackIn,
    db: AsyncSession = Depends(get_session),
):
    """回滚 DWS/ADS 到指定版本。

    权限要求：warehouse.metrics:U
    """
    if not settings.WAREHOUSE_FEATURE_METRIC_AUTOMATION:
        raise HTTPException(status_code=403, detail="指标自动化 feature flag 未开启")
    svc = get_metric_automation_service(db)
    return await svc.rollback_draft(payload.draft_id, payload.draft_type, payload.target_version)


@router.post(
    "/metric-automation/ads-draft",
    summary="生成 ADS 草稿（X0507）",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def metric_automation_generate_ads_draft(
    payload: MetricAutomationAdsDraftIn,
    db: AsyncSession = Depends(get_session),
):
    """从 DWS 聚合/数据集/模型 生成 ADS 消费草稿。

    权限要求：warehouse.metrics:U
    """
    if not settings.WAREHOUSE_FEATURE_METRIC_AUTOMATION:
        raise HTTPException(status_code=403, detail="指标自动化 feature flag 未开启")
    svc = get_metric_automation_service(db)
    result = await svc.generate_ads_draft(payload.source_type, payload.source_id, payload.name, payload.consume_domain)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.get(
    "/metric-automation/ads-impact/{ads_id}",
    summary="ADS 下游影响分析（X0508）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def metric_automation_ads_impact(
    ads_id: int,
    db: AsyncSession = Depends(get_session),
):
    """获取 ADS 发布/变更的下游影响分析。

    权限要求：warehouse.metrics:V
    """
    svc = get_metric_automation_service(db)
    return await svc.get_ads_impact(ads_id)


@router.get(
    "/metric-automation/bi-contract/{asset_type}/{asset_id}",
    summary="BI 消费契约（X0509）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def metric_automation_bi_contract(
    asset_type: str,
    asset_id: int,
    db: AsyncSession = Depends(get_session),
):
    """获取已发布 DWS/ADS View 的 BI 消费说明。

    包括 View 名称、字段说明、权限要求、刷新语义、推荐连接方式。
    权限要求：warehouse.metrics:V
    """
    svc = get_metric_automation_service(db)
    result = await svc.generate_bi_contract(asset_type, asset_id)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.get(
    "/metric-automation/change-plan/{metric_id}",
    summary="指标变更下游更新方案（X0510）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def metric_automation_change_plan(
    metric_id: int,
    db: AsyncSession = Depends(get_session),
):
    """当指标定义变更时，生成下游 DWS/ADS/BI 影响方案。

    返回受影响的 DWS 聚合、ADS 消费资产列表和推荐处理动作。
    默认不自动执行。
    权限要求：warehouse.metrics:V
    """
    svc = get_metric_automation_service(db)
    return await svc.generate_change_plan(metric_id)


@router.get(
    "/metric-automation/refresh-strategy/{asset_type}/{asset_id}",
    summary="获取刷新策略（X0511）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def metric_automation_get_refresh(
    asset_type: str,
    asset_id: int,
    db: AsyncSession = Depends(get_session),
):
    """获取资产刷新策略。View 默认实时查询无需刷新。

    权限要求：warehouse.metrics:V
    """
    svc = get_metric_automation_service(db)
    return await svc.get_refresh_strategy(asset_type, asset_id)


@router.put(
    "/metric-automation/refresh-strategy/{asset_type}/{asset_id}",
    summary="设置刷新策略（X0511）",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def metric_automation_set_refresh(
    asset_type: str,
    asset_id: int,
    strategy: str = Query(..., description="view_realtime / manual / scheduled / upstream_trigger"),
    db: AsyncSession = Depends(get_session),
):
    """设置资产刷新策略。

    权限要求：warehouse.metrics:U
    """
    svc = get_metric_automation_service(db)
    result = await svc.set_refresh_strategy(asset_type, asset_id, strategy)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.post(
    "/metric-automation/refresh/{asset_type}/{asset_id}",
    summary="执行刷新（X0511）",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def metric_automation_refresh(
    asset_type: str,
    asset_id: int,
    trigger_type: str = Query("manual", description="manual / schedule / upstream"),
    db: AsyncSession = Depends(get_session),
):
    """执行资产刷新，记录运行状态，失败保留旧版本。

    权限要求：warehouse.metrics:U
    """
    svc = get_metric_automation_service(db)
    return await svc.refresh_asset(asset_type, asset_id, trigger_type)


@router.get(
    "/metric-automation/refresh-runs/{asset_type}/{asset_id}",
    summary="刷新运行记录（X0511）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def metric_automation_refresh_runs(
    asset_type: str,
    asset_id: int,
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_session),
):
    """获取资产刷新运行记录。

    权限要求：warehouse.metrics:V
    """
    svc = get_metric_automation_service(db)
    return await svc.get_refresh_runs(asset_type, asset_id, limit)


@router.get(
    "/metric-automation/timeline/{metric_id}",
    summary="指标自动化审计时间线（X0512）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def metric_automation_timeline(
    metric_id: int,
    db: AsyncSession = Depends(get_session),
):
    """获取指标自动化全链路审计时间线。

    记录解析、草稿生成、预览、门禁、发布、回滚的审计链路。
    权限要求：warehouse.metrics:V
    """
    svc = get_metric_automation_service(db)
    return await svc.get_timeline(metric_id)


# ==================== Z03 L4 全自动级联 ====================

from app.warehouse.schemas import (
    L4AutoApprovalCreate, L4AutoApprovalOut, L4AutoApprovalAction,
    L4CascadeRuleOut, L4CascadeRuleUpdate,
)


@router.post(
    "/l4-auto/approvals",
    summary="创建 L4 全自动试点申请",
    response_model=L4AutoApprovalOut,
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def create_l4_approval(
    payload: L4AutoApprovalCreate,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
):
    """为指标申请 L4 全自动级联试点。系统自动评估风险等级。"""
    from app.core.config import settings
    from app.warehouse.models import L4AutoApproval
    from app.datasets.models import WarehouseMetric

    if not settings.WAREHOUSE_FEATURE_L4_FULL_AUTO:
        raise HTTPException(status_code=403, detail="L4 全自动功能未启用")

    # 检查指标是否存在
    metric = await db.get(WarehouseMetric, payload.metric_id)
    if not metric:
        raise HTTPException(status_code=404, detail=f"指标不存在: {payload.metric_id}")

    # 检查是否已有审批记录
    existing = await db.execute(
        select(L4AutoApproval).where(
            L4AutoApproval.metric_id == payload.metric_id,
            L4AutoApproval.status.in_(["pending", "approved"]),
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="该指标已有审批记录")

    # 风险自动评估
    risk_info = await _assess_l4_risk(payload.metric_id, db)

    approval = L4AutoApproval(
        metric_id=payload.metric_id,
        subject_area=metric.subject_area,
        risk_level=risk_info["risk_level"],
        max_auto_frequency=payload.max_auto_frequency,
        auto_rollback_enabled=payload.auto_rollback_enabled,
        status="pending",
        requested_by=user.login_name if user else None,
        reason=payload.reason,
    )
    db.add(approval)
    await db.commit()
    await db.refresh(approval)

    return L4AutoApprovalOut(
        id=approval.id,
        metric_id=approval.metric_id,
        metric_code=metric.metric_code or "",
        metric_name=metric.metric_name or "",
        subject_area=approval.subject_area,
        risk_level=approval.risk_level,
        max_auto_frequency=approval.max_auto_frequency,
        auto_rollback_enabled=approval.auto_rollback_enabled,
        status=approval.status,
        requested_by=approval.requested_by,
        reason=approval.reason,
        created_at=approval.created_at,
        updated_at=approval.updated_at,
    )


@router.get(
    "/l4-auto/approvals",
    summary="列出 L4 试点审批记录",
    response_model=list[L4AutoApprovalOut],
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def list_l4_approvals(
    status: Optional[str] = Query(None, description="pending/approved/rejected/revoked"),
    metric_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_session),
):
    """列出 L4 试点审批记录，可按状态或指标筛选。"""
    from app.warehouse.models import L4AutoApproval
    from app.datasets.models import WarehouseMetric

    stmt = select(L4AutoApproval).order_by(L4AutoApproval.created_at.desc())
    if status:
        stmt = stmt.where(L4AutoApproval.status == status)
    if metric_id:
        stmt = stmt.where(L4AutoApproval.metric_id == metric_id)

    approvals = (await db.execute(stmt)).scalars().all()
    out = []
    for a in approvals:
        metric = await db.get(WarehouseMetric, a.metric_id)
        out.append(L4AutoApprovalOut(
            id=a.id, metric_id=a.metric_id,
            metric_code=metric.metric_code if metric else "",
            metric_name=metric.metric_name if metric else "",
            subject_area=a.subject_area, risk_level=a.risk_level,
            max_auto_frequency=a.max_auto_frequency,
            auto_rollback_enabled=a.auto_rollback_enabled,
            status=a.status, requested_by=a.requested_by,
            approved_by=a.approved_by, reason=a.reason,
            created_at=a.created_at, updated_at=a.updated_at,
        ))
    return out


@router.put(
    "/l4-auto/approvals/{approval_id}/approve",
    summary="审批通过 L4 试点申请",
    response_model=L4AutoApprovalOut,
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def approve_l4_approval(
    approval_id: int,
    payload: L4AutoApprovalAction = L4AutoApprovalAction(),
    db: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
):
    """管理员审批通过 L4 试点申请。"""
    from app.warehouse.models import L4AutoApproval
    from app.datasets.models import WarehouseMetric

    approval = await db.get(L4AutoApproval, approval_id)
    if not approval:
        raise HTTPException(status_code=404, detail="审批记录不存在")
    if approval.status != "pending":
        raise HTTPException(status_code=409, detail=f"当前状态 {approval.status} 不可审批")

    # 高风险指标不可审批
    if approval.risk_level != "low":
        raise HTTPException(status_code=422, detail=f"仅低风险指标可通过 L4 审批，当前风险等级: {approval.risk_level}")

    approval.status = "approved"
    approval.approved_by = user.login_name if user else None
    approval.reason = (approval.reason or "") + (f" [审批备注: {payload.reason}]" if payload.reason else "")
    await db.commit()
    await db.refresh(approval)

    metric = await db.get(WarehouseMetric, approval.metric_id)
    return L4AutoApprovalOut(
        id=approval.id, metric_id=approval.metric_id,
        metric_code=metric.metric_code if metric else "",
        metric_name=metric.metric_name if metric else "",
        subject_area=approval.subject_area, risk_level=approval.risk_level,
        max_auto_frequency=approval.max_auto_frequency,
        auto_rollback_enabled=approval.auto_rollback_enabled,
        status=approval.status, requested_by=approval.requested_by,
        approved_by=approval.approved_by, reason=approval.reason,
        created_at=approval.created_at, updated_at=approval.updated_at,
    )


@router.put(
    "/l4-auto/approvals/{approval_id}/reject",
    summary="驳回 L4 试点申请",
    response_model=L4AutoApprovalOut,
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def reject_l4_approval(
    approval_id: int,
    payload: L4AutoApprovalAction = L4AutoApprovalAction(),
    db: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
):
    """管理员驳回 L4 试点申请。"""
    from app.warehouse.models import L4AutoApproval
    from app.datasets.models import WarehouseMetric

    approval = await db.get(L4AutoApproval, approval_id)
    if not approval:
        raise HTTPException(status_code=404, detail="审批记录不存在")
    if approval.status != "pending":
        raise HTTPException(status_code=409, detail=f"当前状态 {approval.status} 不可驳回")

    approval.status = "rejected"
    approval.approved_by = user.login_name if user else None
    approval.reason = (approval.reason or "") + (f" [驳回原因: {payload.reason}]" if payload.reason else "")
    await db.commit()
    await db.refresh(approval)

    metric = await db.get(WarehouseMetric, approval.metric_id)
    return L4AutoApprovalOut(
        id=approval.id, metric_id=approval.metric_id,
        metric_code=metric.metric_code if metric else "",
        metric_name=metric.metric_name if metric else "",
        subject_area=approval.subject_area, risk_level=approval.risk_level,
        max_auto_frequency=approval.max_auto_frequency,
        auto_rollback_enabled=approval.auto_rollback_enabled,
        status=approval.status, requested_by=approval.requested_by,
        approved_by=approval.approved_by, reason=approval.reason,
        created_at=approval.created_at, updated_at=approval.updated_at,
    )


@router.delete(
    "/l4-auto/approvals/{approval_id}",
    summary="撤销 L4 试点申请",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def revoke_l4_approval(
    approval_id: int,
    db: AsyncSession = Depends(get_session),
):
    """撤销 L4 试点申请。"""
    from app.warehouse.models import L4AutoApproval

    approval = await db.get(L4AutoApproval, approval_id)
    if not approval:
        raise HTTPException(status_code=404, detail="审批记录不存在")

    approval.status = "revoked"
    await db.commit()
    return {"ok": True}


async def _assess_l4_risk(metric_id: int, db: AsyncSession) -> dict:
    """评估指标的 L4 风险等级（统一入口，复用 L4RiskAssessmentService）。"""
    from app.warehouse.service.l4_risk import L4RiskAssessmentService
    svc = L4RiskAssessmentService(db)
    return await svc.assess(metric_id)


# ---- Z0302: L4 级联规则 CRUD ----


@router.get(
    "/l4-auto/rules/{metric_id}",
    summary="获取指标 L4 级联规则",
    response_model=L4CascadeRuleOut,
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def get_l4_cascade_rule(
    metric_id: int,
    db: AsyncSession = Depends(get_session),
):
    """获取指标的 L4 全自动级联规则配置。"""
    from app.warehouse.models import L4CascadeRule

    result = await db.execute(
        select(L4CascadeRule).where(L4CascadeRule.metric_id == metric_id)
    )
    rule = result.scalar_one_or_none()
    if not rule:
        return L4CascadeRuleOut(metric_id=metric_id)
    return L4CascadeRuleOut(
        metric_id=rule.metric_id,
        trigger_conditions=rule.trigger_conditions or [],
        risk_strategies=rule.risk_strategies or {},
        max_frequency=rule.max_frequency,
        auto_rollback=rule.auto_rollback,
        notify_on_success=rule.notify_on_success,
        notify_on_block=rule.notify_on_block,
        notify_on_fail=rule.notify_on_fail,
    )


@router.put(
    "/l4-auto/rules/{metric_id}",
    summary="更新指标 L4 级联规则",
    response_model=L4CascadeRuleOut,
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def update_l4_cascade_rule(
    metric_id: int,
    payload: L4CascadeRuleUpdate,
    db: AsyncSession = Depends(get_session),
):
    """更新或创建指标的 L4 全自动级联规则。仅已审批的指标可配置。"""
    from app.warehouse.models import L4CascadeRule, L4AutoApproval

    # 校验：仅已审批的指标可配置规则
    approval = (await db.execute(
        select(L4AutoApproval).where(
            L4AutoApproval.metric_id == metric_id,
            L4AutoApproval.status == "approved",
        )
    )).scalar_one_or_none()
    if not approval:
        raise HTTPException(status_code=403, detail="仅已审批的 L4 试点指标可配置级联规则")
    if approval.risk_level != "low":
        raise HTTPException(status_code=422, detail=f"仅低风险指标可配置 L4 级联规则，当前风险等级: {approval.risk_level}")

    result = await db.execute(
        select(L4CascadeRule).where(L4CascadeRule.metric_id == metric_id)
    )
    rule = result.scalar_one_or_none()

    from app.warehouse.service.l4_cascade import L4_ALL_TRIGGERS as ALLOWED_TRIGGERS
    update_data = payload.model_dump(exclude_unset=True)
    tc = update_data.get("trigger_conditions", rule.trigger_conditions if rule else None)
    if tc is not None:
        if not tc:
            raise HTTPException(status_code=422, detail="触发条件不能为空，至少选择一个")
        for t in tc:
            if t not in ALLOWED_TRIGGERS:
                raise HTTPException(status_code=422, detail=f"非法触发条件: {t}，允许值: {ALLOWED_TRIGGERS}")
    if rule is None:
        rule = L4CascadeRule(metric_id=metric_id, **update_data)
        db.add(rule)
    else:
        for key, val in update_data.items():
            setattr(rule, key, val)
    await db.commit()
    await db.refresh(rule)

    return L4CascadeRuleOut(
        metric_id=rule.metric_id,
        trigger_conditions=rule.trigger_conditions or [],
        risk_strategies=rule.risk_strategies or {},
        max_frequency=rule.max_frequency,
        auto_rollback=rule.auto_rollback,
        notify_on_success=rule.notify_on_success,
        notify_on_block=rule.notify_on_block,
        notify_on_fail=rule.notify_on_fail,
    )


# ---- Z0304/Z0305: 紧急停止、回滚、审计 ----


from app.warehouse.service.l4_cascade import is_emergency_stopped as _l4_stopped, set_emergency_stop as _l4_set_stop


@router.get(
    "/l4-auto/status",
    summary="查询 L4 运行状态",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def get_l4_status():
    """返回 L4 全自动级联当前状态。"""
    from app.core.config import settings
    return {
        "emergency_stop": _l4_stopped(),
        "feature_enabled": settings.WAREHOUSE_FEATURE_L4_FULL_AUTO,
    }


@router.post(
    "/l4-auto/emergency-stop",
    summary="紧急停止 L4 全自动",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def l4_emergency_stop(
    reason: Optional[str] = Query(None),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """紧急停止所有 L4 全自动级联任务（写入 DB + 更新内存缓存）。"""
    from app.warehouse.models import L4RuntimeControl
    from datetime import UTC, datetime as dt_real

    ctrl = await db.get(L4RuntimeControl, 1)
    if ctrl is None:
        ctrl = L4RuntimeControl(id=1, max_pilot_metrics=5)
        db.add(ctrl)
    ctrl.emergency_stop = True
    ctrl.emergency_stop_reason = reason or "管理员手动紧急停止"
    ctrl.emergency_stop_by = user.login_name if user else "unknown"
    ctrl.emergency_stop_at = dt_real.now(UTC)
    await db.commit()

    _l4_set_stop(True)
    log_msg = f"L4 全自动紧急停止" + (f": {reason}" if reason else "")
    logger.warning(log_msg, extra={"user": user.login_name if user else "unknown"})
    return {"ok": True, "message": log_msg}


@router.post(
    "/l4-auto/resume",
    summary="恢复 L4 全自动",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def l4_resume(
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """恢复 L4 全自动级联运行（写入 DB + 更新内存缓存）。"""
    from app.warehouse.models import L4RuntimeControl

    ctrl = await db.get(L4RuntimeControl, 1)
    if ctrl:
        ctrl.emergency_stop = False
        await db.commit()
    _l4_set_stop(False)
    return {"ok": True, "message": "L4 全自动已恢复"}


@router.post(
    "/l4-auto/executions/{execution_id}/confirm",
    summary="用户确认 REVIEW_REQUIRED 后继续执行剩余链路",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def l4_confirm_and_continue(
    execution_id: int,
    db: AsyncSession = Depends(get_session),
):
    """REVIEW_REQUIRED 状态：用户确认后，从 pending context 恢复执行剩余链路。"""
    from app.automation.models import AutomationExecution
    from app.warehouse.models import L4PendingExecution
    from app.warehouse.service.l4_cascade import L4CascadeEngine

    exec_rec = await db.get(AutomationExecution, execution_id)
    if not exec_rec:
        raise HTTPException(status_code=404, detail="执行记录不存在")

    # 查找关联的 pending execution
    pending = (await db.execute(
        select(L4PendingExecution).where(
            L4PendingExecution.execution_id == execution_id,
            L4PendingExecution.risk_state == "review_required",
            L4PendingExecution.status == "pending",
        ).order_by(L4PendingExecution.id.desc()).limit(1)
    )).scalar_one_or_none()

    if not pending:
        raise HTTPException(status_code=404, detail="未找到待确认的 L4 pending context")

    exec_rec.status = "running"
    await db.commit()

    engine = L4CascadeEngine(db, trace_id=pending.trace_id or f"l4_confirm_{execution_id}", execution_id=execution_id)
    result = await engine.resume_from_pending(pending.id, "review_required")

    # 更新 execution 最终状态
    result_status = result.get("status", "failed")
    exec_rec.status = "success" if result_status == "success" else result_status
    if result.get("error"):
        exec_rec.error_message = result.get("error", "")[:1000]
    await db.commit()

    return {"ok": True, "execution_id": execution_id, "pending_id": pending.id, "result": result}


@router.post(
    "/l4-auto/executions/{execution_id}/approve-continue",
    summary="管理员审批通过 APPROVAL_REQUIRED 后继续执行",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def l4_approve_and_continue(
    execution_id: int,
    db: AsyncSession = Depends(get_session),
):
    """APPROVAL_REQUIRED 状态：管理员审批通过后，从 pending context 恢复执行剩余链路。"""
    from app.automation.models import AutomationExecution
    from app.warehouse.models import L4PendingExecution
    from app.warehouse.service.l4_cascade import L4CascadeEngine

    exec_rec = await db.get(AutomationExecution, execution_id)
    if not exec_rec:
        raise HTTPException(status_code=404, detail="执行记录不存在")

    pending = (await db.execute(
        select(L4PendingExecution).where(
            L4PendingExecution.execution_id == execution_id,
            L4PendingExecution.risk_state == "approval_required",
            L4PendingExecution.status == "pending",
        ).order_by(L4PendingExecution.id.desc()).limit(1)
    )).scalar_one_or_none()

    if not pending:
        raise HTTPException(status_code=404, detail="未找到待审批的 L4 pending context")

    exec_rec.status = "running"
    await db.commit()

    engine = L4CascadeEngine(db, trace_id=pending.trace_id or f"l4_approve_{execution_id}", execution_id=execution_id)
    result = await engine.resume_from_pending(pending.id, "approval_required")

    # 更新 execution 最终状态
    result_status = result.get("status", "failed")
    exec_rec.status = "success" if result_status == "success" else result_status
    if result.get("error"):
        exec_rec.error_message = result.get("error", "")[:1000]
    await db.commit()

    return {"ok": True, "execution_id": execution_id, "pending_id": pending.id, "result": result}


@router.post(
    "/l4-auto/rollback/{metric_id}",
    summary="一键回滚指标最近一次 L4 自动发布",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def l4_rollback_metric(
    metric_id: int,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
):
    """回滚指定指标最近一次 L4 自动发布（完整回滚：DWS→ADS→BI契约→审计）。"""
    from app.warehouse.service.l4_rollback import L4RollbackService
    svc = L4RollbackService(db)
    operator = user.login_name if user else "system"
    return await svc.rollback_latest(metric_id, operator=operator)


@router.get(
    "/l4-auto/timeline/{metric_id}",
    summary="L4 全自动审计时间线",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def l4_timeline(
    metric_id: int,
    db: AsyncSession = Depends(get_session),
):
    """获取指标 L4 全自动级联执行时间线（优先从结构化审计表读取）。"""
    from app.warehouse.models import L4AuditStep

    # 从结构化审计表读取所有步骤
    steps_query = (await db.execute(
        select(L4AuditStep).where(
            L4AuditStep.metric_id == metric_id,
        ).order_by(L4AuditStep.created_at.desc(), L4AuditStep.step_order.asc()).limit(100)
    )).scalars().all()

    # 按 trace_id 分组
    events_map: dict[str, dict] = {}
    for s in steps_query:
        tid = s.trace_id
        if tid not in events_map:
            events_map[tid] = {
                "trace_id": tid,
                "execution_id": s.execution_id,
                "metric_id": s.metric_id,
                "started_at": s.started_at.isoformat() if s.started_at else None,
                "finished_at": s.finished_at.isoformat() if s.finished_at else None,
                "steps": [],
            }
        events_map[tid]["steps"].append({
            "step_code": s.step_code,
            "step_name": s.step_name,
            "step_order": s.step_order,
            "status": s.status,
            "risk_level": s.risk_level,
            "error_message": s.error_message,
            "operator": s.operator,
            "started_at": s.started_at.isoformat() if s.started_at else None,
            "finished_at": s.finished_at.isoformat() if s.finished_at else None,
            "input_snapshot": s.input_snapshot,
            "output_snapshot": s.output_snapshot,
        })

    # 补充 automation_executions（用于回滚等操作）
    from app.automation.models import AutomationExecution
    auto_execs = (await db.execute(
        select(AutomationExecution).where(
            AutomationExecution.biz_type == "metric",
            AutomationExecution.biz_id == str(metric_id),
        ).order_by(AutomationExecution.started_at.desc()).limit(20)
    )).scalars().all()

    exec_events = []
    for ae in auto_execs:
        exec_events.append({
            "execution_id": ae.id,
            "trigger_type": ae.trigger_type,
            "status": ae.status,
            "started_at": ae.started_at.isoformat() if ae.started_at else None,
            "finished_at": ae.finished_at.isoformat() if ae.finished_at else None,
        })

    return {
        "metric_id": metric_id,
        "events": list(events_map.values()),
        "executions": exec_events,
        "summary": {"total_events": len(events_map), "total_steps": len(steps_query)},
    }


@router.get(
    "/l4-auto/summary",
    summary="L4 全自动运行摘要（最近 24h）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def l4_summary(
    db: AsyncSession = Depends(get_session),
):
    """返回最近 24h L4 全自动级联运行摘要。"""
    from datetime import timedelta, UTC, datetime as dt
    from app.automation.models import AutomationExecution

    since = dt.now(UTC) - timedelta(hours=24)
    from app.warehouse.service.l4_cascade import L4_ALL_TRIGGERS
    rows = (await db.execute(
        select(AutomationExecution.status, func.count().label("cnt")).where(
            AutomationExecution.trigger_type.in_(L4_ALL_TRIGGERS),
            AutomationExecution.started_at >= since,
        ).group_by(AutomationExecution.status)
    )).all()

    stats = {row.status: row.cnt for row in rows}
    total = sum(stats.values())

    return {
        "total": total,
        "success": stats.get("success", 0),
        "blocked": stats.get("review_required", 0) + stats.get("approval_required", 0),
        "failed": stats.get("failed", 0),
        "skipped": stats.get("skipped", 0),
        "emergency_stopped": _l4_stopped(),
        "period_hours": 24,
    }


@router.get(
    "/l4-auto/executions",
    summary="L4 运行记录列表（分页）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def l4_executions_list(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Optional[str] = Query(None, description="success/partial_failed/failed/review_required"),
    trigger_type: Optional[str] = Query(None),
    metric_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_session),
):
    """L4 运行记录分页列表，支持按状态/触发方式/指标筛选。"""
    from datetime import timedelta, UTC, datetime as dt_real
    from app.automation.models import AutomationExecution, AutomationActionExecution
    from app.warehouse.service.l4_cascade import L4_ALL_TRIGGERS

    stmt = select(AutomationExecution).where(
        AutomationExecution.trigger_type.in_(L4_ALL_TRIGGERS),
    )
    if status:
        stmt = stmt.where(AutomationExecution.status == status)
    if trigger_type:
        stmt = stmt.where(AutomationExecution.trigger_type == trigger_type)
    if metric_id:
        stmt = stmt.where(AutomationExecution.biz_id == str(metric_id))

    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
    execs = (await db.execute(
        stmt.order_by(AutomationExecution.started_at.desc())
        .offset((page - 1) * page_size).limit(page_size)
    )).scalars().all()

    items = []
    for e in execs:
        # 取第一个 action 的 output 摘要
        action = (await db.execute(
            select(AutomationActionExecution).where(
                AutomationActionExecution.execution_id == e.id,
            ).order_by(AutomationActionExecution.action_index).limit(1)
        )).scalar_one_or_none()
        output_summary = (action.output_snapshot or {}).get("status", "") if action else ""
        items.append({
            "execution_id": e.id,
            "trigger_type": e.trigger_type,
            "biz_id": e.biz_id,
            "status": e.status,
            "started_at": e.started_at.isoformat() if e.started_at else None,
            "finished_at": e.finished_at.isoformat() if e.finished_at else None,
            "error_message": e.error_message,
            "output_summary": output_summary,
        })

    return {"items": items, "total": total, "page": page, "page_size": page_size}


# ==================== R04 快照管理 ====================

from app.warehouse.service import get_snapshot_service


@router.get("/snapshots", summary="快照任务列表", dependencies=[Depends(require_op("warehouse.modeling", "V"))])
async def list_snapshots(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200), db: AsyncSession = Depends(get_session)):
    return await get_snapshot_service(db).list_jobs(page=page, page_size=page_size)


@router.post("/snapshots", summary="创建快照任务", status_code=201, dependencies=[Depends(require_op("warehouse.modeling", "C"))])
async def create_snapshot(payload: SnapshotJobIn, db: AsyncSession = Depends(get_session)):
    return await get_snapshot_service(db).create_job(payload.model_dump())


@router.patch("/snapshots/{job_id}", summary="更新快照任务", dependencies=[Depends(require_op("warehouse.modeling", "U"))])
async def update_snapshot(job_id: int, payload: SnapshotJobUpdateIn, db: AsyncSession = Depends(get_session)):
    result = await get_snapshot_service(db).update_job(job_id, payload.model_dump(exclude_none=True))
    if result is None: raise HTTPException(status_code=404, detail=f"快照任务不存在: {job_id}")
    return result


@router.delete("/snapshots/{job_id}", summary="删除快照任务", status_code=204, dependencies=[Depends(require_op("warehouse.modeling", "D"))])
async def delete_snapshot(job_id: int, db: AsyncSession = Depends(get_session)):
    ok = await get_snapshot_service(db).delete_job(job_id)
    if not ok: raise HTTPException(status_code=404, detail=f"快照任务不存在: {job_id}")


@router.post("/snapshots/{job_id}/trigger", summary="手动触发快照", status_code=201, dependencies=[Depends(require_op("warehouse.modeling", "U"))])
async def trigger_snapshot(job_id: int, payload: SnapshotTriggerIn, db: AsyncSession = Depends(get_session)):
    result = await get_snapshot_service(db).trigger_snapshot(job_id, payload.period_value)
    if "error" in result: raise HTTPException(status_code=404, detail="快照任务不存在")
    return result


@router.get("/snapshots/runs", summary="快照运行记录", dependencies=[Depends(require_op("warehouse.modeling", "V"))])
async def list_snapshot_runs(job_id: int = Query(None), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200), db: AsyncSession = Depends(get_session)):
    return await get_snapshot_service(db).list_runs(job_id=job_id, page=page, page_size=page_size)


# ==================== SCD 拉链 (R0403) ====================

from app.warehouse.service import get_scd_service


@router.get("/scd-configs", summary="SCD 配置列表", dependencies=[Depends(require_op("warehouse.modeling", "V"))])
async def list_scd_configs(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200), db: AsyncSession = Depends(get_session)):
    return await get_scd_service(db).list_configs(page=page, page_size=page_size)


@router.post("/scd-configs", summary="创建 SCD 配置", status_code=201, dependencies=[Depends(require_op("warehouse.modeling", "C"))])
async def create_scd_config(payload: ScdConfigIn, db: AsyncSession = Depends(get_session)):
    return await get_scd_service(db).create_config(payload.model_dump())


@router.patch("/scd-configs/{config_id}", summary="更新 SCD 配置", dependencies=[Depends(require_op("warehouse.modeling", "U"))])
async def update_scd_config(config_id: int, payload: ScdConfigUpdateIn, db: AsyncSession = Depends(get_session)):
    result = await get_scd_service(db).update_config(config_id, payload.model_dump(exclude_none=True))
    if result is None: raise HTTPException(status_code=404, detail="SCD 配置不存在")
    return result


@router.delete("/scd-configs/{config_id}", summary="删除 SCD 配置", status_code=204, dependencies=[Depends(require_op("warehouse.modeling", "D"))])
async def delete_scd_config(config_id: int, db: AsyncSession = Depends(get_session)):
    ok = await get_scd_service(db).delete_config(config_id)
    if not ok: raise HTTPException(status_code=404, detail="SCD 配置不存在")


@router.post("/scd-configs/{config_id}/execute", summary="执行 SCD 拉链", dependencies=[Depends(require_op("warehouse.modeling", "U"))])
async def execute_scd(config_id: int, db: AsyncSession = Depends(get_session)):
    result = await get_scd_service(db).execute_scd(config_id)
    if "error" in result: raise HTTPException(status_code=400, detail=result.get("detail", result["error"]))
    return result


@router.get("/scd-runs", summary="SCD 执行记录", dependencies=[Depends(require_op("warehouse.modeling", "V"))])
async def list_scd_runs(config_id: int = Query(None), page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200), db: AsyncSession = Depends(get_session)):
    return await get_scd_service(db).list_runs(config_id=config_id, page=page, page_size=page_size)


@router.get("/scd-detect-candidates", summary="检测表 SCD 候选字段", dependencies=[Depends(require_op("warehouse.modeling", "V"))])
async def detect_scd_candidates(table_name: str = Query(...), db: AsyncSession = Depends(get_session)):
    return await get_scd_service(db).detect_candidates(table_name)


# ==================== ADS 组装与发布 (R0702 + R0704) ====================

from app.warehouse.service import get_ads_service


@router.get("/ads-definitions", summary="ADS 定义列表", dependencies=[Depends(require_op("warehouse.service", "V"))])
async def list_ads_definitions(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200), status: str = Query(None), db: AsyncSession = Depends(get_session)):
    return await get_ads_service(db).list_definitions(page=page, page_size=page_size, status=status)


@router.post("/ads-definitions", summary="创建 ADS 定义", status_code=201, dependencies=[Depends(require_op("warehouse.service", "C"))])
async def create_ads_definition(payload: AdsDefinitionIn, db: AsyncSession = Depends(get_session)):
    svc = get_ads_service(db)
    data = payload.model_dump()
    validate_result = await svc.validate(data)
    if not validate_result["valid"]:
        raise HTTPException(status_code=400, detail={"validation_errors": validate_result["errors"]})
    return await svc.create_definition(data)


@router.get("/ads-definitions/{def_id}", summary="ADS 定义详情", dependencies=[Depends(require_op("warehouse.service", "V"))])
async def get_ads_definition(def_id: int, db: AsyncSession = Depends(get_session)):
    result = await get_ads_service(db).get_definition(def_id)
    if result is None: raise HTTPException(status_code=404, detail="ADS 定义不存在")
    return result


@router.patch("/ads-definitions/{def_id}", summary="更新 ADS 定义", dependencies=[Depends(require_op("warehouse.service", "U"))])
async def update_ads_definition(def_id: int, payload: AdsDefinitionUpdateIn, db: AsyncSession = Depends(get_session)):
    result = await get_ads_service(db).update_definition(def_id, payload.model_dump(exclude_none=True))
    if result is None: raise HTTPException(status_code=404, detail="ADS 定义不存在")
    return result


@router.delete("/ads-definitions/{def_id}", summary="删除 ADS 定义", status_code=204, dependencies=[Depends(require_op("warehouse.service", "D"))])
async def delete_ads_definition(def_id: int, db: AsyncSession = Depends(get_session)):
    ok = await get_ads_service(db).delete_definition(def_id)
    if not ok: raise HTTPException(status_code=404, detail="ADS 定义不存在")


@router.get("/ads-definitions/{def_id}/preview", summary="预览 ADS 组装结果", dependencies=[Depends(require_op("warehouse.service", "V"))])
async def preview_ads(def_id: int, db: AsyncSession = Depends(get_session)):
    result = await get_ads_service(db).preview(def_id)
    if "error" in result: raise HTTPException(status_code=404, detail="ADS 定义不存在")
    return result


@router.post("/ads-definitions/validate", summary="校验 ADS 配置", dependencies=[Depends(require_op("warehouse.service", "U"))])
async def validate_ads_definition(payload: AdsDefinitionIn, db: AsyncSession = Depends(get_session)):
    return await get_ads_service(db).validate(payload.model_dump())


@router.post("/ads-definitions/{def_id}/publish", summary="发布 ADS 为消费资产", dependencies=[Depends(require_op("warehouse.service", "U"))])
async def publish_ads(def_id: int, targets: list[str] = Query(...), db: AsyncSession = Depends(get_session)):
    result = await get_ads_service(db).publish(def_id, targets)
    if "error" in result:
        code = 404 if result["error"] == "not_found" else 400
        raise HTTPException(status_code=code, detail=result.get("detail", result["error"]))
    return result


@router.post("/ads-definitions/{def_id}/unpublish", summary="撤回 ADS 发布", dependencies=[Depends(require_op("warehouse.service", "U"))])
async def unpublish_ads(def_id: int, db: AsyncSession = Depends(get_session)):
    result = await get_ads_service(db).unpublish(def_id)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result.get("detail", result["error"]))
    return result


@router.get("/ads-sources", summary="可用的 DWS 来源列表", dependencies=[Depends(require_op("warehouse.modeling", "V"))])
async def list_ads_sources(db: AsyncSession = Depends(get_session)):
    return await get_ads_service(db).list_sources()


@router.get("/ads-available-dimensions", summary="可用维度列表（ADS 组装参考）", dependencies=[Depends(require_op("warehouse.modeling", "V"))])
async def list_ads_dimensions(db: AsyncSession = Depends(get_session)):
    return await get_ads_service(db).list_dimensions()


# ==================== 复合指标组件 CRUD (MR0201-MR0213) ====================


@router.get(
    "/metrics/{metric_id}/components",
    summary="列出复合指标组件",
    response_model=list[MetricComponentOut],
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def list_metric_components(
    metric_id: int,
    db: AsyncSession = Depends(get_session),
):
    """列出指标的所有组件，关联聚合定义信息。

    权限要求：warehouse.metrics:V
    """
    from app.datasets.models import WarehouseMetric
    m = await db.get(WarehouseMetric, metric_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"指标不存在: {metric_id}")

    svc = get_component_service(db)
    return await svc.list_components(metric_id)


@router.post(
    "/metrics/{metric_id}/components",
    summary="创建复合指标组件",
    status_code=201,
    dependencies=[Depends(require_op("warehouse.metrics", "C"))],
)
async def create_metric_component(
    metric_id: int,
    payload: MetricComponentCreateIn,
    db: AsyncSession = Depends(get_session),
):
    """创建组件。

    校验：
    - component_code 在同一指标下唯一（MR0204）
    - 聚合定义已发布（MR0205）
    - 维度对齐（MR0206）
    权限要求：warehouse.metrics:C
    """
    from app.datasets.models import WarehouseMetric
    m = await db.get(WarehouseMetric, metric_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"指标不存在: {metric_id}")

    svc = get_component_service(db)
    try:
        result = await svc.create_component(metric_id, payload.model_dump())
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put(
    "/metrics/{metric_id}/components/{component_id}",
    summary="更新复合指标组件",
    dependencies=[Depends(require_op("warehouse.metrics", "U"))],
)
async def update_metric_component(
    metric_id: int,
    component_id: int,
    payload: MetricComponentUpdateIn,
    db: AsyncSession = Depends(get_session),
):
    """更新组件。

    仅更新显式传入的字段。变更 aggregate_id 时重新校验聚合已发布状态。
    权限要求：warehouse.metrics:U
    """
    svc = get_component_service(db)
    try:
        data = payload.model_dump(exclude_unset=True)
        result = await svc.update_component(component_id, data)
        if result is None:
            raise HTTPException(status_code=404, detail=f"组件不存在: {component_id}")
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete(
    "/metrics/{metric_id}/components/{component_id}",
    summary="删除复合指标组件",
    status_code=204,
    dependencies=[Depends(require_op("warehouse.metrics", "D"))],
)
async def delete_metric_component(
    metric_id: int,
    component_id: int,
    db: AsyncSession = Depends(get_session),
):
    """删除组件。

    权限要求：warehouse.metrics:D
    """
    svc = get_component_service(db)
    ok = await svc.delete_component(component_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"组件不存在: {component_id}")
    await db.commit()
    return None


@router.post(
    "/metrics/{metric_id}/components/batch",
    summary="批量保存复合指标组件（MR0213）",
    dependencies=[Depends(require_op("warehouse.metrics", "C"))],
)
async def batch_save_metric_components(
    metric_id: int,
    payload: MetricComponentBatchIn,
    db: AsyncSession = Depends(get_session),
):
    """批量保存组件，一次性创建聚合定义+组件。

    流程：
    1. 删除指标下所有已有组件（全量替换）
    2. 创建 new_aggregates 中的聚合定义
    3. 创建 components 中的组件（is_auto_created 标记）
    权限要求：warehouse.metrics:C
    """
    from app.datasets.models import WarehouseMetric
    m = await db.get(WarehouseMetric, metric_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"指标不存在: {metric_id}")

    svc = get_component_service(db)
    try:
        data = payload.model_dump()
        data["metric_id"] = metric_id
        result = await svc.batch_save_components(metric_id, data)
        await db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post(
    "/metrics/decompose-formula",
    summary="公式拆解（MR0207）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def decompose_metric_formula(
    payload: FormulaDecomposeIn,
    db: AsyncSession = Depends(get_session),
):
    """检测比率公式并拆解为 numerator/denominator 组件。

    调用 AI 公式翻译逻辑检测公式结构：
    - 识别 / 除法运算符（比率公式标志）
    - 拆解出分子、分母表达式
    - 返回组件的建议配置和维度推断
    权限要求：warehouse.metrics:V
    """
    svc = get_component_service(db)
    try:
        result = await svc.decompose_formula(
            payload.formula_expr, payload.dataset_id, payload.metric_code
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ==================== Phase 3: 结果解释与消费侧 (MR0301-MR0305) ====================


class MetricExplainOut(BaseModel):
    """MR0301: 指标解释上下文"""
    metric_id: int
    metric_code: str
    metric_name: str
    metric_type: str
    formula_expr: Optional[str] = None
    business_definition: Optional[str] = None
    calculation_desc: Optional[str] = None
    components: list[dict] = []
    combination_rule: Optional[str] = None
    period: Optional[str] = None
    result_summary: Optional[dict] = None
    # MR0302: 口径版本
    computed_at: Optional[str] = None
    metric_version: Optional[int] = None


class MetricAiContextOut(BaseModel):
    """MR0305: AI-ready 上下文输出（整改计划 3 增强）"""
    metric: dict
    period: str
    permission_level: str = "summary_only"
    dimensions: Optional[dict] = None
    measures: Optional[dict] = None
    summary_value: Optional[Any] = None
    row_count: Optional[int] = None
    lineage: list[str] = []
    warnings: list[dict] = []
    explanation: Optional[str] = None


def _sanitize_measure_values(measure_values: dict) -> dict:
    """只保留标量聚合值，过滤内部错误键(_errors)与复杂结构。

    满足 MR0305 整改计划 3：
    - 不把 _errors 等内部键当作普通 measure 返回
    - 只保留 int/float/str/None 标量，避免嵌套结构进入 AI 上下文
    """
    allowed: dict = {}
    if not measure_values:
        return allowed
    for k, v in measure_values.items():
        if k.startswith("_"):
            continue
        if isinstance(v, (int, float, str)) or v is None:
            allowed[k] = v
        # list/dict 等复杂结构一律丢弃，不进入 AI 上下文
    return allowed


def _sanitize_dimension_values(dimension_values: dict) -> dict:
    """维度值只保留标量，过滤内部键（fail-closed 安全裁剪）。"""
    allowed: dict = {}
    if not dimension_values:
        return allowed
    for k, v in dimension_values.items():
        if k.startswith("_"):
            continue
        if isinstance(v, (int, float, str)) or v is None:
            allowed[k] = v
    return allowed


def _build_ai_context_warnings(result_value: dict | None) -> list[dict]:
    """将 result.value['warnings'] 字典转换为结构化 warning 列表。

    result.value['warnings'] 形如：
        {"denominator_zero_count": N, "denominator_zero_dimension_values": [...]}
    转换为：
        [{"code": "denominator_zero", "message": "..."}]
    """
    if not result_value:
        return []
    raw = result_value.get("warnings")
    if not raw:
        return []
    warnings: list[dict] = []
    if isinstance(raw, dict):
        dz_count = raw.get("denominator_zero_count")
        if dz_count:
            warnings.append({
                "code": "denominator_zero",
                "message": f"部分维度分母为 0，rate 返回 null（共 {dz_count} 个维度）",
            })
    elif isinstance(raw, list):
        for w in raw:
            if isinstance(w, dict):
                warnings.append(w)
    return warnings


def _write_ai_context_audit(db, user, metric_id, period,
                             dimension_key, dimension_value,
                             permission_level, returned_fields) -> None:
    """在 GET /ai-context 内部写审计，避免调用方忘记补打点。

    action 使用专用 ai_context_view；记录维度过滤、权限级别、实际回传字段清单。
    """
    import uuid
    from datetime import datetime

    trace_id = str(uuid.uuid4())[:16]
    audit = AutomationAuditEvent(
        trace_id=trace_id,
        metric_id=metric_id,
        asset_type="metric",
        asset_id=metric_id,
        action="ai_context_view",
        status="success",
        actor_id=user.id,
        input_json={
            "metric_id": metric_id,
            "period": period,
            "dimension_filter": {
                "dimension_key": dimension_key,
                "dimension_value": dimension_value,
            },
            "permission_level": permission_level,
            "returned_fields": returned_fields,
        },
        created_at=datetime.utcnow(),
    )
    db.add(audit)



@router.get(
    "/metrics/{metric_id}/explain",
    summary="指标解释上下文（MR0301）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def get_metric_explain(
    metric_id: int,
    period: Optional[str] = Query(None, description="指定周期则包含结果摘要"),
    db: AsyncSession = Depends(get_session),
):
    """获取指标的完整解释上下文，用于结果详情页的解释卡片。

    包含：
    - 指标基本信息（编码、名称、类型、公式、业务定义）
    - 组件配置（分子/分母/组合规则）
    - 口径版本和计算时间（MR0302）
    - 指定周期时附带结果摘要

    权限要求：warehouse.metrics:V
    """
    from app.datasets.models import WarehouseMetric
    from app.warehouse.models import MetricComponent, DwsAggregateDefinition, MetricResult

    m = await db.get(WarehouseMetric, metric_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"指标不存在: {metric_id}")

    # 加载组件
    comps = (await db.execute(
        select(MetricComponent)
        .where(MetricComponent.metric_id == metric_id)
        .order_by(MetricComponent.display_order)
    )).scalars().all()

    component_list = []
    combination_rule = None
    if comps:
        roles = [c.role for c in comps]
        # 构建组合规则
        numerator_role = next((c for c in comps if c.role == "numerator"), None)
        denominator_role = next((c for c in comps if c.role == "denominator"), None)
        if numerator_role and denominator_role:
            combination_rule = f"{numerator_role.component_name} / {denominator_role.component_name}"

        for c in comps:
            agg_name = None
            agg_label = None
            if c.aggregate_id:
                agg = await db.get(DwsAggregateDefinition, c.aggregate_id)
                if agg:
                    agg_name = agg.name
                    agg_label = agg.label or agg.name
            component_list.append({
                "id": c.id,
                "role": c.role,
                "component_code": c.component_code,
                "component_name": c.component_name,
                "expression": c.expression,
                "aggregate_name": agg_name,
                "aggregate_label": agg_label,
                "is_auto_created": c.is_auto_created,
            })

    # 加载结果摘要（如果指定了周期）
    result_summary = None
    computed_at = None
    if period:
        result = (await db.execute(
            select(MetricResult)
            .where(MetricResult.metric_id == metric_id)
            .where(MetricResult.period == period)
            .order_by(MetricResult.id.desc())
            .limit(1)
        )).scalars().first()
        if result:
            result_summary = result.value
            computed_at = result.computed_at.isoformat() if result.computed_at else None

    return MetricExplainOut(
        metric_id=metric_id,
        metric_code=m.metric_code,
        metric_name=m.metric_name,
        metric_type=m.metric_type,
        formula_expr=m.formula_expr,
        business_definition=m.business_definition,
        calculation_desc=m.calculation_desc,
        components=component_list,
        combination_rule=combination_rule,
        period=period,
        result_summary=result_summary,
        computed_at=computed_at,
        metric_version=m.version,
    )


@router.get(
    "/metrics/{metric_id}/ai-context",
    summary="AI-ready 上下文输出（MR0305 整改计划 3）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def get_metric_ai_context(
    metric_id: int,
    period: str = Query(..., description="计算周期"),
    dimension_key: Optional[str] = Query(None, description="维度过滤键，如 department，用于定位具体解释对象"),
    dimension_value: Optional[str] = Query(None, description="维度过滤值，如 销售部"),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """为 AI 消费提供指标上下文（MR0305 整改计划 3）。

    权限裁剪（spec 第 20 节）：
    - 只返回授权字段和必要聚合结果，不暴露未授权员工明细、薪酬敏感字段、
      原始凭证、连接配置、凭证、token。
    - 管理员（is_super_admin / 有数据范围权限）：返回 dimension_values + measure_values（真实聚合值）
    - 普通用户（summary_only）：仅返回 summary_value，不返回任何行明细（fail closed）
    - 始终不返回 rows 数组、employee_name / salary_detail / credential / password / token 等敏感字段
    """
    from app.datasets.models import WarehouseMetric, DataSet
    from app.warehouse.models import MetricResultRow
    from app.permissions.masker import _is_super_admin

    m = await db.get(WarehouseMetric, metric_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"指标不存在: {metric_id}")

    # 加载结果（取该周期最新一次）
    result = (await db.execute(
        select(MetricResult)
        .where(MetricResult.metric_id == metric_id)
        .where(MetricResult.period == period)
        .order_by(MetricResult.id.desc())
        .limit(1)
    )).scalars().first()

    if result is None:
        raise HTTPException(status_code=404, detail=f"该周期无计算结果: {period}")

    # 加载结果行
    rows = (await db.execute(
        select(MetricResultRow)
        .where(MetricResultRow.result_id == result.id)
        .order_by(MetricResultRow.row_index)
    )).scalars().all()

    # 权限判定：管理员(full) / 普通用户(summary_only)
    is_admin = await _is_super_admin(user, db)
    permission_level = "full" if is_admin else "summary_only"

    result_value = result.value or {}
    summary_value = result_value.get("summary_value")

    dimensions = None
    measures = None
    row_count = len(rows) if rows else 0

    # 维度过滤：定位具体解释对象行
    target_row = None
    if dimension_key and dimension_value is not None and rows:
        for r in rows:
            dv = r.dimension_values or {}
            if dv.get(dimension_key) == dimension_value:
                target_row = r
                break

    if permission_level == "full":
        # 管理员：返回维度值 + 真实聚合度量值（绝不返回类型名）
        if target_row is not None:
            dimensions = _sanitize_dimension_values(target_row.dimension_values)
            measures = _sanitize_measure_values(target_row.measure_values)
        elif rows:
            first_row = rows[0]
            dimensions = _sanitize_dimension_values(first_row.dimension_values)
            measures = _sanitize_measure_values(first_row.measure_values)
    else:
        # 普通用户：仅 summary_value，不返回任何行明细（fail closed）
        measures = {"summary_value": summary_value}

    # 构建解释文本
    explanation_parts = []
    explanation_parts.append(f"指标：{m.metric_name}（{m.metric_code}）")
    explanation_parts.append(f"类型：{m.metric_type}")
    if m.formula_expr:
        explanation_parts.append(f"公式：{m.formula_expr}")
    if m.business_definition:
        explanation_parts.append(f"业务定义：{m.business_definition}")
    if summary_value is not None:
        explanation_parts.append(f"计算结果（周期 {period}）：{summary_value}")
    if permission_level == "full" and measures:
        parts = [f"{k}={v}" for k, v in measures.items() if not k.startswith("_")]
        if parts:
            explanation_parts.append("聚合度量：" + "，".join(parts))

    # 组件 + 血缘摘要（DWD -> DWS -> Result）
    comps = (await db.execute(
        select(MetricComponent)
        .where(MetricComponent.metric_id == metric_id)
        .order_by(MetricComponent.display_order)
    )).scalars().all()

    lineage = []
    if comps:
        for c in comps:
            if c.aggregate_id:
                agg = await db.get(DwsAggregateDefinition, c.aggregate_id)
                if agg:
                    lineage.append(f"DWS {agg.name}")
                    if agg.source_dataset_id:
                        ds = await db.get(DataSet, agg.source_dataset_id)
                        if ds:
                            layer = ds.warehouse_layer or "DWD"
                            label = ds.label or ds.name
                            lineage.append(f"{layer} 数据集 #{ds.id}（{label}）")
    # 血缘摘要链路收尾
    lineage.append(f"Result #{result.id}")

    # 警告（来自 result.value.warnings）
    warnings = _build_ai_context_warnings(result_value)

    # 审计：在 GET 内部写审计，避免调用方忘记补打点
    returned_fields = (
        ["metric", "period", "dimensions", "measures", "lineage", "explanation", "warnings"]
        if permission_level == "full"
        else ["metric", "period", "summary_value", "warnings"]
    )
    _write_ai_context_audit(
        db, user, metric_id, period,
        dimension_key, dimension_value, permission_level, returned_fields,
    )
    await db.commit()

    return MetricAiContextOut(
        metric={
            "metric_code": m.metric_code,
            "metric_name": m.metric_name,
            "metric_type": m.metric_type,
            "period": period,
        },
        period=period,
        permission_level=permission_level,
        dimensions=dimensions,
        measures=measures,
        summary_value=summary_value,
        row_count=row_count,
        lineage=lineage,
        warnings=warnings,
        explanation="\n".join(explanation_parts),
    )

# ==================== MR0303-MR0304: 指标血缘 + 下游引用 ====================


@router.get(
    "/metrics/{metric_id}/lineage",
    summary="指标血缘图（MR0303）",
    dependencies=[Depends(require_op("warehouse.governance", "V"))],
)
async def get_metric_lineage(
    metric_id: int,
    depth: int = Query(DEFAULT_DEPTH, ge=1, le=MAX_DEPTH),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    db: AsyncSession = Depends(get_session),
):
    """指标级血缘图，展示 DWD→DWS→Result 链路。

    从指标出发，向上追溯 DWS 聚合定义 → 数据集 → 原始表，
    向下追踪该指标被哪些报表/下游引用。

    权限要求：warehouse.governance:V
    """
    from app.datasets.models import WarehouseMetric
    from app.warehouse.models import MetricComponent, DwsAggregateDefinition, MetricResult
    from app.warehouse.lineage import LineageBuilder

    m = await db.get(WarehouseMetric, metric_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"指标不存在: {metric_id}")

    builder = LineageBuilder(db)

    # 目标节点：指标本身
    metric_node_id = builder._nid("metric", m.id)
    builder._add_node(metric_node_id, "metric", label=m.metric_name,
                      status=m.status or "draft",
                      detail_route=f"/warehouse/metrics/{m.id}")

    # --- 上游：DWS 聚合定义 ---
    comps = (await db.execute(
        select(MetricComponent)
        .where(MetricComponent.metric_id == metric_id)
        .order_by(MetricComponent.display_order)
    )).scalars().all()

    if comps:
        # 组件模式：每个组件有独立聚合定义
        for c in comps:
            if c.aggregate_id:
                agg = await db.get(DwsAggregateDefinition, c.aggregate_id)
                if agg:
                    dws_id = builder._nid("dws", agg.id)
                    builder._add_node(dws_id, "dws",
                                     label=agg.label or agg.name,
                                     status=agg.status or "draft",
                                     detail_route=f"/warehouse/metrics/{metric_id}")
                    builder._add_edge(dws_id, metric_node_id, "upstream",
                                     "calculation", f"组件 {c.component_name}")
                    # DWS → 数据集
                    if agg.source_dataset_id:
                        ds_id = builder._nid("dataset", agg.source_dataset_id)
                        builder._add_node(ds_id, "dataset", label=f"数据集 #{agg.source_dataset_id}",
                                         status="published")
                        builder._add_edge(ds_id, dws_id, "upstream", "reference", "数据集来源")
    else:
        # 单聚合模式：查已发布的聚合定义
        agg = (await db.execute(
            select(DwsAggregateDefinition)
            .where(DwsAggregateDefinition.metric_id == metric_id)
            .where(DwsAggregateDefinition.status == "published")
            .order_by(DwsAggregateDefinition.updated_at.desc())
            .limit(1)
        )).scalars().first()
        if agg:
            dws_id = builder._nid("dws", agg.id)
            builder._add_node(dws_id, "dws",
                             label=agg.label or agg.name,
                             status=agg.status or "published",
                             detail_route=f"/warehouse/metrics/{metric_id}")
            builder._add_edge(dws_id, metric_node_id, "upstream",
                             "calculation", "聚合计算")
            if agg.source_dataset_id:
                ds_id = builder._nid("dataset", agg.source_dataset_id)
                builder._add_node(ds_id, "dataset", label=f"数据集 #{agg.source_dataset_id}",
                                 status="published")
                builder._add_edge(ds_id, dws_id, "upstream", "reference", "数据集来源")

    # --- 上游：数据集 → 原始表 ---
    if m.related_dataset_id:
        from app.datasets.models import DataSet, DataSetTable
        ds = await db.get(DataSet, m.related_dataset_id)
        if ds:
            ds_id = builder._nid("dataset", ds.id)
            builder._add_node(ds_id, "dataset", label=ds.name,
                             status=ds.status or "draft",
                             detail_route=f"/warehouse/models/{ds.id}")
            builder._add_edge(ds_id, metric_node_id, "upstream",
                             "reference", "指标数据集")

            # 数据集包含的原始表
            tables = (await db.execute(
                select(DataSetTable).where(DataSetTable.dataset_id == ds.id)
            )).scalars().all()
            for t in tables[:limit]:
                tbl_id = builder._nid("table", t.table_name)
                builder._add_node(tbl_id, "table", label=t.table_name,
                                 status="published",
                                 detail_route=f"/warehouse/assets/{t.table_name}")
                builder._add_edge(tbl_id, ds_id, "upstream", "reference", f"别名 {t.alias}")

    # --- 下游：计算结果 ---
    results = (await db.execute(
        select(MetricResult)
        .where(MetricResult.metric_id == metric_id)
        .order_by(MetricResult.id.desc())
        .limit(limit)
    )).scalars().all()
    for r in results[:limit]:
        result_id = builder._nid("result", r.id)
        builder._add_node(result_id, "result",
                         label=f"结果集 {r.period}",
                         status="published",
                         detail_route=f"/warehouse/metrics/{metric_id}")
        builder._add_edge(metric_node_id, result_id, "downstream",
                         "output", f"周期 {r.period}")

    # --- 下游：血缘边记录（报表等下游引用） ---
    from app.warehouse.models import WarehouseLineageEdge
    edges = (await db.execute(
        select(WarehouseLineageEdge)
        .where(WarehouseLineageEdge.source_asset == f"metric:{m.metric_code}")
        .order_by(WarehouseLineageEdge.created_at.desc())
        .limit(limit)
    )).scalars().all()
    for e in edges:
        target_parts = e.target_asset.split(":")
        target_type = target_parts[0] if len(target_parts) > 1 else "unknown"
        target_val = target_parts[1] if len(target_parts) > 1 else e.target_asset
        target_node_id = builder._nid(target_type, target_val)
        builder._add_node(target_node_id, target_type, label=e.target_asset,
                         status="published")
        builder._add_edge(metric_node_id, target_node_id, "downstream",
                         "reference", e.operation)

    # --- 下游：ImpactAnalyzer 扫描指标下游 ---
    if m.related_dataset_id:
        refs, _ = await builder.analyzer.scan_model(m.related_dataset_id)
        for ref in refs[:limit]:
            ref_type = ref["type"]
            ref_id_val = ref["id"]
            ref_node_id = builder._nid(ref_type, ref_id_val)
            builder._add_node(ref_node_id, ref_type, label=ref["name"],
                             status="published" if ref.get("risk_level") == "high" else "draft",
                             detail_route=ref.get("route"))
            builder._add_edge(metric_node_id, ref_node_id, "downstream",
                             "reference", ref.get("usage", "引用"))

    truncated = builder._node_count() >= limit * 3
    return {
        "nodes": list(builder._nodes.values()),
        "edges": builder._edges,
        "truncated": truncated,
        "truncation_message": f"结果过多，已截断至 {limit} 条关联" if truncated else None,
    }


@router.get(
    "/metrics/{metric_id}/downstream-refs",
    summary="指标下游引用列表（MR0304）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def get_metric_downstream_refs(
    metric_id: int,
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
):
    """指标下游引用列表：哪些报表/指标/BI工具引用了此指标。

    权限要求：warehouse.metrics:V
    """
    from app.datasets.models import WarehouseMetric
    from app.warehouse.models import WarehouseLineageEdge

    m = await db.get(WarehouseMetric, metric_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"指标不存在: {metric_id}")

    refs = []

    # 1. 血缘边记录
    edges = (await db.execute(
        select(WarehouseLineageEdge)
        .where(WarehouseLineageEdge.source_asset == f"metric:{m.metric_code}")
        .order_by(WarehouseLineageEdge.created_at.desc())
        .limit(limit)
    )).scalars().all()
    for e in edges:
        refs.append({
            "type": e.target_asset.split(":")[0] if ":" in e.target_asset else "unknown",
            "id": e.target_asset,
            "name": e.target_asset,
            "operation": e.operation,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        })

    # 2. ImpactAnalyzer 扫描（报表/下游指标）
    if m.related_dataset_id:
        impact_refs, _ = await get_impact_analyzer(db).scan_model(m.related_dataset_id)
        for ref in impact_refs[:limit]:
            refs.append({
                "type": ref["type"],
                "id": str(ref["id"]),
                "name": ref["name"],
                "usage": ref.get("usage", ""),
                "risk_level": ref.get("risk_level", "low"),
                "blocking": ref.get("blocking", False),
                "blocking_reason": ref.get("blocking_reason", ""),
                "route": ref.get("route"),
            })

    # 3. 计算结果引用
    from app.warehouse.models import MetricResult
    results = (await db.execute(
        select(MetricResult)
        .where(MetricResult.metric_id == metric_id)
        .order_by(MetricResult.id.desc())
        .limit(limit)
    )).scalars().all()
    for r in results:
        refs.append({
            "type": "result",
            "id": str(r.id),
            "name": f"结果集 {r.period}",
            "period": r.period,
            "computed_at": r.computed_at.isoformat() if r.computed_at else None,
        })

    return {"metric_id": metric_id, "metric_code": m.metric_code, "refs": refs}


# ==================== MR0306: 权限态 + MR0307: 审计事件 ====================


@router.get(
    "/metrics/{metric_id}/results/{result_id}/detail",
    summary="指标结果明细（MR0306 权限态）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def get_metric_result_detail(
    metric_id: int,
    result_id: int,
    period: str = Query(..., description="计算周期"),
    page: int = Query(1, ge=1, description="明细页（MR0101 分页）"),
    page_size: int = Query(50, ge=1, le=500, description="每页行数（MR0101 分页）"),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """指标结果明细，根据用户权限返回不同级别数据：

    - 有明细权限：返回完整 dimension_values + measure_values
    - 无明细权限：只返回汇总值（summary），隐藏维度明细和具体度量

    权限要求：warehouse.metrics:V（基础登录），数据范围权限控制明细可见性
    """
    from app.datasets.models import WarehouseMetric
    from app.warehouse.models import MetricResult, MetricResultRow

    m = await db.get(WarehouseMetric, metric_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"指标不存在: {metric_id}")

    result = await db.get(MetricResult, result_id)
    if result is None or result.metric_id != metric_id:
        raise HTTPException(status_code=404, detail=f"结果不存在: {result_id}")

    # 写入审计事件 (MR0307)
    from app.warehouse.models import AutomationAuditEvent
    from datetime import datetime
    import uuid
    trace_id = str(uuid.uuid4())[:16]
    audit = AutomationAuditEvent(
        trace_id=trace_id,
        metric_id=metric_id,
        asset_type="metric_result",
        asset_id=result_id,
        action="view_detail",
        status="success",
        actor_id=user.id,
        input_json={"metric_id": metric_id, "result_id": result_id, "period": period},
        created_at=datetime.utcnow(),
    )
    db.add(audit)

    # 检查用户是否有数据范围权限看明细
    from app.permissions.masker import _is_super_admin
    is_admin = await _is_super_admin(user, db)

    # 加载结果行
    rows = (await db.execute(
        select(MetricResultRow)
        .where(MetricResultRow.result_id == result_id)
        .order_by(MetricResultRow.row_index)
    )).scalars().all()

    # 分页（MR0101）：明细行可能很多，必须分页返回
    total = len(rows)
    start = (page - 1) * page_size
    page_rows = rows[start:start + page_size]

    result_value = result.value or {}
    summary_value = result_value.get("summary_value")
    dimensions = result_value.get("dimensions", [])
    measures = result_value.get("measures", [])

    if is_admin:
        # 管理员：完整数据（仅当前页）
        detail_rows = []
        for row in page_rows:
            detail_rows.append({
                "dimension_values": row.dimension_values,
                "measure_values": row.measure_values,
                "value": row.value,
            })
        return {
            "metric_id": metric_id,
            "result_id": result_id,
            "period": period,
            "permission_level": "full",
            "summary_value": summary_value,
            "dimensions": dimensions,
            "measures": measures,
            "rows": detail_rows,
            "total": total,
            "page": page,
            "page_size": page_size,
            "computed_at": result.computed_at.isoformat() if result.computed_at else None,
            "warnings": result_value.get("warnings"),
        }
    else:
        # 普通用户：只有汇总值，无明细
        return {
            "metric_id": metric_id,
            "result_id": result_id,
            "period": period,
            "permission_level": "summary_only",
            "summary_value": summary_value,
            "dimensions": dimensions,
            "measures": measures,
            "row_count": total,
            "total": total,
            "page": page,
            "page_size": page_size,
            "rows": None,  # 明细行隐藏
            "computed_at": result.computed_at.isoformat() if result.computed_at else None,
            "warnings": result_value.get("warnings"),
        }


@router.post(
    "/metrics/{metric_id}/results/{result_id}/export-audit",
    summary="导出审计事件（MR0307）",
    dependencies=[Depends(require_op("warehouse.metrics", "E"))],
)
async def export_result_audit(
    metric_id: int,
    result_id: int,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """记录指标结果导出审计事件。

    权限要求：warehouse.metrics:E（导出权限）
    """
    from app.warehouse.models import AutomationAuditEvent
    from datetime import datetime
    import uuid

    trace_id = str(uuid.uuid4())[:16]
    audit = AutomationAuditEvent(
        trace_id=trace_id,
        metric_id=metric_id,
        asset_type="metric_result",
        asset_id=result_id,
        action="export",
        status="success",
        actor_id=user.id,
        input_json={"metric_id": metric_id, "result_id": result_id},
        created_at=datetime.utcnow(),
    )
    db.add(audit)
    await db.flush()

    return {"trace_id": trace_id, "action": "export", "status": "recorded"}


@router.get(
    "/metrics/{metric_id}/results/{result_id}/export",
    summary="指标结果明细导出为 CSV 文件（MR0102 真实文件导出）",
    dependencies=[Depends(require_op("warehouse.metrics", "E"))],
)
async def export_metric_result(
    metric_id: int,
    result_id: int,
    period: str = Query(..., description="计算周期"),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """导出指标结果明细为 CSV（维度列 + 度量列 + 值），触发浏览器下载。

    - 权限：warehouse.metrics:E（导出）+ 数据范围明细权限（管理员）。
    - 非管理员无明细导出权限，返回 403。
    - 自动记录导出审计事件（MR0307）。
    """
    import csv
    import io
    from datetime import datetime
    import uuid
    from app.datasets.models import WarehouseMetric
    from app.warehouse.models import MetricResult, MetricResultRow, AutomationAuditEvent
    from app.permissions.masker import _is_super_admin

    m = await db.get(WarehouseMetric, metric_id)
    if m is None:
        raise HTTPException(status_code=404, detail=f"指标不存在: {metric_id}")
    result = await db.get(MetricResult, result_id)
    if result is None or result.metric_id != metric_id:
        raise HTTPException(status_code=404, detail=f"结果不存在: {result_id}")

    is_admin = await _is_super_admin(user, db)
    if not is_admin:
        raise HTTPException(status_code=403, detail="无数据明细导出权限")

    rows = (await db.execute(
        select(MetricResultRow)
        .where(MetricResultRow.result_id == result_id)
        .order_by(MetricResultRow.row_index)
    )).scalars().all()

    # 收集列（维度列 + 度量列），按行 union 保序
    dim_keys: list[str] = []
    meas_keys: list[str] = []
    for row in rows:
        for k in (row.dimension_values or {}).keys():
            if k not in dim_keys:
                dim_keys.append(k)
        for k in (row.measure_values or {}).keys():
            if k not in meas_keys:
                meas_keys.append(k)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([*dim_keys, *meas_keys, "value"])
    for row in rows:
        dvals = row.dimension_values or {}
        mvals = row.measure_values or {}
        writer.writerow([
            *(dvals.get(k, "") for k in dim_keys),
            *(mvals.get(k, "") for k in meas_keys),
            row.value if row.value is not None else "",
        ])
    csv_bytes = buf.getvalue().encode("utf-8-sig")  # BOM 兼容 Excel

    # 审计（MR0307）
    trace_id = str(uuid.uuid4())[:16]
    db.add(AutomationAuditEvent(
        trace_id=trace_id, metric_id=metric_id, asset_type="metric_result",
        asset_id=result_id, action="export", status="success", actor_id=user.id,
        input_json={"metric_id": metric_id, "result_id": result_id, "period": period, "rows": len(rows)},
        created_at=datetime.utcnow(),
    ))
    await db.commit()

    filename = f"metric_{m.metric_code}_{period}_result.csv"
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.post(
    "/metrics/{metric_id}/ai-explain-audit",
    summary="AI 解释审计事件（MR0307）",
    dependencies=[Depends(require_op("warehouse.metrics", "V"))],
)
async def ai_explain_audit(
    metric_id: int,
    period: str = Query(..., description="计算周期"),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
):
    """记录 AI 解释消费审计事件。

    权限要求：warehouse.metrics:V
    """
    from app.warehouse.models import AutomationAuditEvent
    from datetime import datetime
    import uuid

    trace_id = str(uuid.uuid4())[:16]
    audit = AutomationAuditEvent(
        trace_id=trace_id,
        metric_id=metric_id,
        asset_type="metric",
        asset_id=metric_id,
        action="ai_explain",
        status="success",
        actor_id=user.id,
        input_json={"metric_id": metric_id, "period": period},
        created_at=datetime.utcnow(),
    )
    db.add(audit)
    await db.flush()

    return {"trace_id": trace_id, "action": "ai_explain", "status": "recorded"}
