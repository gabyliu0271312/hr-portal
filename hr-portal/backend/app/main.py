"""FastAPI 应用入口

- /api/v1/health：健康检查（含 DB 探活）
- /api/v1/auth/*：登录、me、改密、SSO 占位
- 启动事件：跑 seed 注入 admin + 菜单 + 超级管理员
"""
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import PlainTextResponse
from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException as StarletteHTTPException
from app.core.request_trace import RequestTraceMiddleware, configure_http_logging, trace_error
from sqlalchemy import text

from app.identity_switch.router import router as identity_switch_router
from app.identity_switch.middleware import IdentitySwitchMiddleware
from app.auth.router import router as auth_router
from app.codegen.router import router as codegen_router
from app.core.config import settings
from app.core.db import AsyncSessionLocal, Base, engine
from app.performance.router import router as performance_auth_router
from app.performance.cycles_router import router as performance_cycles_router
from app.performance.focus_groups_router import router as performance_focus_groups_router
from app.performance.focus_group_members_router import router as performance_focus_group_members_router
from app.performance.projects_router import router as performance_projects_router
from app.performance.reference_detail_router import router as performance_reference_detail_router
from app.performance.column_preferences_router import router as performance_column_preferences_router
from app.performance.okr_router import router as performance_okr_router
from app.performance.rich_text_router import router as performance_rich_text_router
from app.performance.review_360_invites_router import router as review_360_invites_router
from app.performance.review_360_feedback_router import router as review_360_feedback_router
from app.performance.templates_router import router as performance_templates_router
from app.performance.metric_fields_router import router as performance_metric_fields_router
from app.performance.metric_types_router import router as performance_metric_types_router
from app.performance.review_router import router as performance_review_router
from app.performance.tag_fill_questions_router import router as performance_tag_fill_questions_router
from app.performance.workbench_settings_router import consumer_router as performance_workbench_consumer_router
from app.performance.workbench_settings_router import router as performance_workbench_settings_router
from app.performance.other_permission_settings_router import router as performance_other_permission_settings_router
from app.performance.notification_settings_router import router as performance_notification_settings_router
from app.performance.other_settings_router import router as performance_other_settings_router
from app.performance.field_settings_router import router as performance_field_settings_router
from app.performance.assessment_method_settings_router import router as performance_assessment_method_settings_router
from app.performance.subject_visibility_router import router as performance_subject_visibility_router
from app.performance.role_configuration_router import router as performance_role_configuration_router
from app.performance.auth_rules_router import router as performance_auth_rules_router
from app.performance.seed import PerformanceBootstrapConfigurationError
from app.data.columns_router import router as columns_router
from app.ai.employee_profile_fields_router import router as employee_profile_fields_router
from app.data.router import router as data_router
from app.datasets.calculated_fields import router as dataset_calculated_fields_router
from app.datasets.router import router as datasets_router
from app.datasources.router import router as datasources_router
from app.field_category.router import router as field_cat_router
from app.menus.router import router as menus_router
from app.master_data.router import router as master_data_router, record_router as master_record_router
from app.reports.router import router as reports_router
from app.roles.router import router as roles_router
from app.scheduler.engine import init_engine
from app.scheduler.router import router as scheduler_router
from app.scopes.router import router as scopes_router
from app.seed import run_seed
from app.trees.router import router as trees_router
from app.push.router import router as push_router
from app.admin.tables_router import router as admin_tables_router
from app.ai.router import router as ai_router
from app.integrations.feishu.router import router as feishu_router
from app.automation.router import router as automation_router
from app.data_compare.router import router as data_compare_router
from app.allocation.router import router as allocation_router
from app.allocation_result.router import router as allocation_result_router
from app.payroll_result.router import router as payroll_result_router
from app.ai_formula.router import router as ai_formula_router
from app.cost_allocation.router import router as cost_allocation_router
from app.warehouse.router import router as warehouse_router
from app.warehouse.api_service.router import router as api_service_router
from app.warehouse.subscription.router import router as subscription_router
from app.warehouse.service_monitor.router import router as service_monitor_router
from app.system.router import router as system_logs_router
from app.tools.router import router as tools_router
from app.table_tools.router import router as table_tools_router
from app.users.router import router as users_router
from app.ucp.router import router as ucp_router
from app.mapping.router import router as mapping_router
from app.mapping.cost_center_router import router as cost_center_mapping_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
configure_http_logging()
logger = logging.getLogger("hr-portal")


async def _wait_for_db_ready(max_wait_seconds: int = 60) -> None:
    """等数据库可真正执行查询再继续。

    pg_isready / healthcheck 在容器重启时会过早报健康，此刻 Postgres 仍在
    崩溃恢复（the database system is starting up），SELECT 会抛错。动态表注册
    依赖查库，必须等到能真正查询，否则会静默退化成「缺表」的半残进程。
    """
    import asyncio

    delay = 0.5
    waited = 0.0
    while True:
        try:
            async with AsyncSessionLocal() as _s:
                await _s.execute(text("SELECT 1"))
            return
        except Exception as e:
            if waited >= max_wait_seconds:
                raise RuntimeError(
                    f"数据库在 {max_wait_seconds}s 内未就绪，启动中止"
                ) from e
            logger.warning("[startup] DB 未就绪，%.1fs 后重试：%s", delay, e)
            await asyncio.sleep(delay)
            waited += delay
            delay = min(delay * 2, 5.0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动：等 DB 真正可查询（避免重启时撞上 Postgres 崩溃恢复）
    await _wait_for_db_ready()

    # 启动：确保新模型表存在（无 migration 时的兜底 create_all）
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    except Exception as e:
        logger.warning("[startup] create_all skip: %s", e)

    # 启动：跑 seed
    try:
        await run_seed(AsyncSessionLocal)
    except PerformanceBootstrapConfigurationError:
        logger.critical("[startup] performance bootstrap configuration is unsafe")
        raise
    except Exception as e:
        logger.exception("[startup] seed failed: %s", e)

    # 适配器代码由 Python 注册表维护，资源配置页从数据库注册表读取。
    try:
        from app.ucp.builtin_adapter_definitions import ensure_builtin_adapter_definitions

        async with AsyncSessionLocal() as db:
            created_count = await ensure_builtin_adapter_definitions(db)
        if created_count:
            logger.info("[startup] registered %s built-in UCP adapters", created_count)
    except Exception as e:
        logger.exception("[startup] built-in adapter bootstrap failed: %s", e)

    # 标准 SaaS 能力包只注册平台可识别的业务定义；不调用第三方接口。
    try:
        from app.ucp.feishu_recruit_capability import ensure_feishu_recruit_capability_package

        async with AsyncSessionLocal() as db:
            package = await ensure_feishu_recruit_capability_package(db)
        logger.info("[startup] ensured standard SaaS capability package: %s", package.package_code)
    except Exception as e:
        logger.exception("[startup] standard SaaS capability bootstrap failed: %s", e)

    # 启动：加载用户新建的动态表到 DATA_TABLES / PERIOD_TABLES
    # 失败时直接抛出，阻断启动 —— 配合 restart: unless-stopped 自动重试，
    # 绝不带病对外服务（缺表会导致整个数据集字段不显示）
    from app.data.dynamic_loader import load_dynamic_tables
    async with AsyncSessionLocal() as _s:
        await load_dynamic_tables(_s)

    # 启动：给所有数据集的关联键补建索引（加速报表 JOIN）
    try:
        from app.datasets.indexing import ensure_indexes_for_all_datasets
        async with AsyncSessionLocal() as _s:
            n = await ensure_indexes_for_all_datasets(_s)
            logger.info("[startup] ensured join indexes for %s relations", n)
    except Exception as e:
        logger.exception("[startup] ensure join indexes failed: %s", e)

    # 启动调度器：加载所有 enabled jobs
    scheduler_engine = init_engine(AsyncSessionLocal)
    try:
        await scheduler_engine.start()
    except Exception as e:
        logger.exception("[startup] scheduler start failed: %s", e)

    # 启动 L4 紧急停止引擎：注入 session factory
    try:
        from app.warehouse.service.l4_cascade import init_l4_session_factory
        init_l4_session_factory(AsyncSessionLocal)
    except Exception as e:
        logger.exception("[startup] l4 session factory init failed: %s", e)

    yield

    try:
        await scheduler_engine.shutdown()
    except Exception:
        pass
    from app.integrations.feishu.feishu_client import close_feishu_reads
    await close_feishu_reads()
    await engine.dispose()


app = FastAPI(
    title=settings.APP_NAME,
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


@app.get(f"{settings.API_PREFIX}/health")
async def health() -> dict:
    db_ok = False
    db_error: str | None = None
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            db_ok = True
    except Exception as e:
        db_error = str(e)

    return {
        "status": "ok" if db_ok else "degraded",
        "app": settings.APP_NAME,
        "env": settings.APP_ENV,
        "db": {"ok": db_ok, "error": db_error},
    }


@app.get(f"{settings.API_PREFIX}/")
async def root() -> dict:
    return {"message": f"{settings.APP_NAME} API", "docs": "/docs"}


# ===== 路由挂载 =====
app.add_middleware(IdentitySwitchMiddleware)
app.add_middleware(RequestTraceMiddleware, prefix=settings.API_PREFIX)


@app.exception_handler(StarletteHTTPException)
async def traced_http_error(request, exc):
    trace_error(exc.detail)
    return await http_exception_handler(request, exc)


@app.exception_handler(500)
async def unhandled_error(request, exc):
    return PlainTextResponse("Internal Server Error", status_code=500, headers={"X-Request-ID": request.state.request_id})

app.include_router(identity_switch_router, prefix=settings.API_PREFIX)
app.include_router(auth_router, prefix=settings.API_PREFIX)
app.include_router(performance_auth_router, prefix=settings.API_PREFIX)
app.include_router(performance_cycles_router, prefix=settings.API_PREFIX)
app.include_router(performance_focus_groups_router, prefix=settings.API_PREFIX)
app.include_router(performance_focus_group_members_router, prefix=settings.API_PREFIX)
app.include_router(performance_projects_router, prefix=settings.API_PREFIX)
app.include_router(performance_reference_detail_router, prefix=settings.API_PREFIX)
app.include_router(performance_column_preferences_router, prefix=settings.API_PREFIX)
app.include_router(performance_okr_router, prefix=settings.API_PREFIX)
app.include_router(performance_rich_text_router, prefix=settings.API_PREFIX)
app.include_router(review_360_invites_router, prefix=settings.API_PREFIX)
app.include_router(review_360_feedback_router, prefix=settings.API_PREFIX)
app.include_router(performance_templates_router, prefix=settings.API_PREFIX)
app.include_router(performance_metric_fields_router, prefix=settings.API_PREFIX)
app.include_router(performance_metric_types_router, prefix=settings.API_PREFIX)
app.include_router(performance_review_router, prefix=settings.API_PREFIX)
app.include_router(performance_tag_fill_questions_router, prefix=settings.API_PREFIX)
app.include_router(performance_workbench_settings_router, prefix=settings.API_PREFIX)
app.include_router(performance_workbench_consumer_router, prefix=settings.API_PREFIX)
app.include_router(performance_other_permission_settings_router, prefix=settings.API_PREFIX)
app.include_router(performance_notification_settings_router, prefix=settings.API_PREFIX)
app.include_router(performance_other_settings_router, prefix=settings.API_PREFIX)
app.include_router(performance_field_settings_router, prefix=settings.API_PREFIX)
app.include_router(performance_assessment_method_settings_router, prefix=settings.API_PREFIX)
app.include_router(performance_subject_visibility_router, prefix=settings.API_PREFIX)
app.include_router(performance_role_configuration_router, prefix=settings.API_PREFIX)
app.include_router(performance_auth_rules_router, prefix=settings.API_PREFIX)
app.include_router(ai_router, prefix=settings.API_PREFIX)
app.include_router(codegen_router, prefix=settings.API_PREFIX)
app.include_router(users_router, prefix=settings.API_PREFIX)
app.include_router(roles_router, prefix=settings.API_PREFIX)
app.include_router(menus_router, prefix=settings.API_PREFIX)
app.include_router(master_data_router, prefix=settings.API_PREFIX)
app.include_router(master_record_router, prefix=settings.API_PREFIX)
app.include_router(field_cat_router, prefix=settings.API_PREFIX)
app.include_router(datasources_router, prefix=settings.API_PREFIX)
app.include_router(data_router, prefix=settings.API_PREFIX)
app.include_router(columns_router, prefix=settings.API_PREFIX)
app.include_router(employee_profile_fields_router, prefix=settings.API_PREFIX)
app.include_router(trees_router, prefix=settings.API_PREFIX)
app.include_router(reports_router, prefix=settings.API_PREFIX)
app.include_router(scheduler_router, prefix=settings.API_PREFIX)
app.include_router(scopes_router, prefix=settings.API_PREFIX)
app.include_router(datasets_router, prefix=settings.API_PREFIX)
app.include_router(dataset_calculated_fields_router, prefix=settings.API_PREFIX)
app.include_router(ai_formula_router, prefix=settings.API_PREFIX)
app.include_router(system_logs_router, prefix=settings.API_PREFIX)
app.include_router(tools_router, prefix=settings.API_PREFIX)
app.include_router(table_tools_router, prefix=settings.API_PREFIX)
app.include_router(cost_allocation_router, prefix=settings.API_PREFIX)
app.include_router(allocation_router, prefix=settings.API_PREFIX)
app.include_router(allocation_result_router, prefix=settings.API_PREFIX)
app.include_router(payroll_result_router, prefix=settings.API_PREFIX)
app.include_router(admin_tables_router, prefix=settings.API_PREFIX)
app.include_router(push_router, prefix=settings.API_PREFIX)
app.include_router(feishu_router, prefix=settings.API_PREFIX)
app.include_router(automation_router, prefix=settings.API_PREFIX)
app.include_router(data_compare_router, prefix=settings.API_PREFIX)
app.include_router(ucp_router, prefix=settings.API_PREFIX)
app.include_router(warehouse_router, prefix=settings.API_PREFIX)
app.include_router(mapping_router, prefix=settings.API_PREFIX)
app.include_router(cost_center_mapping_router, prefix=settings.API_PREFIX)
app.include_router(api_service_router, prefix=settings.API_PREFIX)
app.include_router(subscription_router, prefix=settings.API_PREFIX)
app.include_router(service_monitor_router, prefix=settings.API_PREFIX)
