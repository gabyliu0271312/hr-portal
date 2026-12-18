import { createRouter, createWebHistory, START_LOCATION } from 'vue-router'
import type { RouteRecordRaw } from 'vue-router'
import { useUserStore } from '@/stores/user'
import { getPerformanceToken, getToken, hasTabSession, PORTAL_TOKEN_KEY, setToken, setUnauthorizedHandler } from '@/api/client'
import { receiveSettingsSession, SETTINGS_SESSION_HASH } from '@/utils/performanceSettingsNavigation'
import { performanceEntry, performanceHome, performanceReturnPath } from '@/utils/performanceFeishu'
import { performanceApi } from '@/api/performance'
import { canAccessSettingsPage, settingsHome } from '@/utils/performanceSettingsAccess'
import { resolvePageTitle } from '@/utils/pageTitle'
import { employeeSwitchSession, clearEmployeeSwitch } from '@/stores/identitySwitch'
import { identitySwitchApi } from '@/api/identitySwitch'

const developmentRoutes: RouteRecordRaw[] = []
if (import.meta.env.DEV) {
  const gallery = import.meta.glob('../components/performance/dev-gallery/GalleryPage.vue')['../components/performance/dev-gallery/GalleryPage.vue']
  if (gallery) developmentRoutes.push({
    path: 'dev/gallery/performance',
    name: 'DevGalleryPerformance',
    component: gallery,
    meta: { label: '绩效组件陈列页（Figma 导入用）', menuCode: null, dev: true },
  })
}

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'Login',
    component: () => import('@/views/auth/Login.vue'),
    meta: { public: true },
  },
  {
    path: performanceEntry,
    name: 'PerformanceFeishuEntry',
    component: () => import('@/views/auth/FeishuCallback.vue'),
    meta: { public: true },
  },
  {
    path: '/auth/performance/feishu/callback',
    name: 'PerformanceFeishuCallback',
    component: () => import('@/views/auth/FeishuCallback.vue'),
    meta: { public: true },
  },
  {
    path: '/auth/feishu/callback',
    name: 'FeishuCallback',
    component: () => import('@/views/auth/FeishuCallback.vue'),
    meta: { public: true },
  },
  {
    path: '/',
    component: () => import('@/layouts/Default.vue'),
    children: [
      {
        path: '',
        redirect: '/home',
      },
      {
        path: 'home',
        name: 'Home',
        component: () => import('@/views/Home.vue'),
        meta: { label: '首页', menuCode: null },
      },
      ...developmentRoutes,
      {
        path: 'system/users',
        name: 'SystemUsers',
        component: () => import('@/views/system/Users.vue'),
        meta: { label: '用户管理', menuCode: 'system.users' },
      },
      {
        path: 'system/roles',
        name: 'SystemRoles',
        component: () => import('@/views/system/Roles.vue'),
        meta: { label: '角色配置', menuCode: 'system.roles' },
      },
      {
        path: 'system/identity-management',
        name: 'SystemIdentityManagement',
        component: () => import('@/views/system/IdentityManagement.vue'),
        meta: { label: '身份管理', menuCode: 'system.identity_management' },
      },
      {
        path: 'system/scopes',
        name: 'SystemScopes',
        component: () => import('@/views/system/Scopes.vue'),
        meta: { label: '管理单元', menuCode: 'system.scopes' },
      },
      {
        path: 'system/field-categories',
        name: 'SystemFieldCategories',
        component: () => import('@/views/system/FieldCategory.vue'),
        meta: { label: '字段分类', menuCode: 'system.field_categories' },
      },
      {
        path: 'system/field-columns',
        name: 'SystemFieldColumns',
        component: () => import('@/views/system/FieldColumns.vue'),
        meta: { label: '字段管理', menuCode: 'system.field_columns' },
      },
      {
        path: 'system/master-entities',
        name: 'MasterDataEntities',
        component: () => import('@/views/system/MasterDataEntities.vue'),
        meta: { label: '主数据定义', menuCode: 'system.master_entities' },
      },
      {
        path: 'master-data/overview',
        name: 'MasterDataOverview',
        component: () => import('@/views/master-data/Overview.vue'),
        meta: { label: '主数据概览', menuCode: 'master_data.overview' },
      },
      {
        path: 'system/compensation-caps',
        name: 'SystemCompensationCaps',
        component: () => import('@/views/system/CompensationCaps.vue'),
        meta: { label: '补偿金上限维护', menuCode: 'system.compensation_caps' },
      },
      {
        path: 'system/document-templates',
        name: 'SystemDocumentTemplates',
        component: () => import('@/views/system/DocumentTemplates.vue'),
        meta: { label: '模板维护', menuCode: 'system.document_templates' },
      },
      {
        path: 'system/ai-config',
        name: 'SystemAiConfig',
        component: () => import('@/views/system/AiConfig.vue'),
        meta: { label: 'AI 基础配置', menuCode: 'system.ai_config' },
      },
      {
        path: 'system/function-library',
        name: 'SystemFunctionLibrary',
        component: () => import('@/views/system/FunctionLibrary.vue'),
        meta: { label: '函数库管理', menuCode: 'system.function_library' },
      },
      {
        path: 'system/logs/ai',
        name: 'SystemAiLogs',
        component: () => import('@/views/system/SystemLogs.vue'),
        meta: { label: 'AI 调用日志', menuCode: 'system.logs.ai' },
      },
      {
        path: 'system/logs/operation',
        name: 'SystemOperationLogs',
        component: () => import('@/views/system/OperationLogs.vue'),
        meta: { label: '操作日志', menuCode: 'system.logs.operation' },
      },
      {
        path: 'system/data-compare',
        name: 'DataCompareTaskList',
        component: () => import('@/views/system/DataCompareTaskList.vue'),
        meta: { label: '数据对比', menuCode: 'system.data_compare' },
      },
      {
        path: 'datasource/endpoints',
        name: 'DatasourceEndpoints',
        component: () => import('@/views/datasource/Endpoints.vue'),
        meta: { label: '接口配置', menuCode: 'datasource.endpoints' },
      },
      {
        path: 'datasource/sync-runs',
        name: 'DatasourceSyncRuns',
        component: () => import('@/views/datasource/SyncRuns.vue'),
        meta: { label: '同步历史', menuCode: 'datasource.sync_runs' },
      },
      // ===== UCP 数据连接平台（导航重构 v2：7 项四字菜单，扁平化）=====
      {
        path: 'ucp',
        name: 'UcpIndex',
        component: () => import('@/views/ucp/UcpOverview.vue'),
        meta: { label: '数据连接概览', menuCode: 'ucp' },
      },
      { path: 'ucp/systems', name: 'UcpSystems', component: () => import('@/views/ucp/tabs/SystemsTabView.vue'), meta: { label: '接入系统', menuCode: 'ucp.systems' } },
      { path: 'ucp/connector-catalog', name: 'UcpConnectorCatalog', component: () => import('@/views/ucp/ConnectorCatalogView.vue'), meta: { label: '接入类型管理', menuCode: 'ucp.connector_catalog' } },
      { path: 'ucp/pipelines', name: 'UcpPipelines', component: () => import('@/views/ucp/PipelineListView.vue'), meta: { label: '流程编排', menuCode: 'ucp.pipelines' } },
      { path: 'ucp/pipelines/designer', name: 'UcpPipelineDesigner', component: () => import('@/views/ucp/PipelineDesignerView.vue'), meta: { label: '流程设计器', menuCode: 'ucp.pipelines', hideInMenu: true, hideAside: true } },
      { path: 'ucp/runs', name: 'UcpRuns', component: () => import('@/views/ucp/PipelineExecList.vue'), meta: { label: '运行中心', menuCode: 'ucp.executions' } },
      { path: 'ucp/runs/:id', name: 'UcpRunDetail', component: () => import('@/views/ucp/PipelineExecDetail.vue'), meta: { label: '运行详情', menuCode: 'ucp.executions', hideInMenu: true } },
      { path: 'ucp/events', name: 'UcpEvents', component: () => import('@/views/ucp/EventListView.vue'), meta: { label: '事件处理', menuCode: 'ucp.events' } },
      { path: 'ucp/events/triggers', name: 'UcpTriggers', component: () => import('@/views/ucp/PipelineTriggerConfigView.vue'), meta: { label: '触发规则', menuCode: 'ucp.events', hideInMenu: true } },
      { path: 'ucp/events/dead-letters', name: 'UcpDeadLetters', component: () => import('@/views/ucp/DeadLetterListView.vue'), meta: { label: '死信队列', menuCode: 'ucp.events', hideInMenu: true } },
      { path: 'ucp/events/:eventId', name: 'UcpEventDetail', component: () => import('@/views/ucp/EventDetailView.vue'), meta: { label: '事件详情', menuCode: 'ucp.events', hideInMenu: true } },
      { path: 'ucp/monitor', name: 'UcpMonitor', component: () => import('@/views/ucp/MonitorDashboardView.vue'), meta: { label: '监控告警', menuCode: 'ucp.monitor' } },
      { path: 'ucp/monitor/ingest-batches', name: 'UcpIngestBatches', component: () => import('@/views/ucp/WarehouseIngestBatchView.vue'), meta: { label: '入仓批次', menuCode: 'ucp.monitor' } },
      { path: 'ucp/monitor/templates', name: 'UcpNotificationTemplates', component: () => import('@/views/ucp/NotificationTemplateList.vue'), meta: { label: '通知模板', menuCode: 'ucp.monitor', hideInMenu: true } },
      { path: 'ucp/scenarios', name: 'UcpScenarios', component: () => import('@/views/ucp/ScenarioListView.vue'), meta: { label: '场景方案', menuCode: 'ucp.scenarios' } },
      { path: 'ucp/scenarios/oa-sync', name: 'UcpOaSync', component: () => import('@/views/ucp/OaSyncView.vue'), meta: { label: 'OA 组织同步', menuCode: 'ucp.scenarios', hideInMenu: true } },
      { path: 'ucp/scenarios/external-accounts', name: 'UcpExternalAccounts', component: () => import('@/views/ucp/ExternalAccountListView.vue'), meta: { label: '外部账号', menuCode: 'ucp.scenarios', hideInMenu: true } },
      { path: 'ucp/scenarios/account-lifecycle', name: 'UcpAccountLifecycle', component: () => import('@/views/ucp/AccountLifecycleRuleView.vue'), meta: { label: '????????', menuCode: 'ucp.scenarios', hideInMenu: true } },
      { path: 'ucp/assets', name: 'UcpAssetCatalog', component: () => import('@/views/ucp/AssetCatalogView.vue'), meta: { label: '资产治理', menuCode: 'ucp.assets' } },
      // 旧路由重定向
      { path: 'ucp/executions', redirect: '/ucp/runs' },
      { path: 'ucp/executions/:id', redirect: (to: any) => ({ path: `/ucp/runs/${to.params.id}` }) },
      { path: 'ucp/triggers', redirect: '/ucp/events/triggers' },
      { path: 'ucp/dead-letters', redirect: '/ucp/events/dead-letters' },
      { path: 'ucp/oa-sync', redirect: '/ucp/scenarios/oa-sync' },
      { path: 'ucp/external-accounts', redirect: '/ucp/scenarios/external-accounts' },
      { path: 'ucp/pipeline-designer', redirect: '/ucp/pipelines/designer' },
      { path: 'ucp/pipeline-designer/:templateCode', redirect: (to: any) => ({ path: '/ucp/pipelines/designer', query: { code: to.params.templateCode } }) },
      { path: 'ucp/pipelines/create', redirect: '/ucp/pipelines/designer' },
      { path: 'ucp/pipelines/:id/edit', redirect: (to: any) => ({ path: '/ucp/pipelines/designer', query: { code: to.params.id } }) },
      { path: 'ucp/notification-templates', redirect: '/ucp/monitor/templates' },
      // 隐藏路由（详情页/管理页，不在侧边栏显示）
      { path: 'ucp/credentials', name: 'UcpCredentials', component: () => import('@/views/ucp/CredentialListView.vue'), meta: { label: '凭证管理', menuCode: 'ucp.systems', hideInMenu: true } },
      { path: 'ucp/approvals', name: 'UcpApprovals', component: () => import('@/views/ucp/ApprovalInboxView.vue'), meta: { label: '审批中心', menuCode: 'ucp.scenarios', hideInMenu: true } },
      { path: 'ucp/circuits', name: 'UcpCircuitBreaker', component: () => import('@/views/ucp/CircuitBreakerStatus.vue'), meta: { label: '熔断与限流', menuCode: 'ucp.monitor', hideInMenu: true } },
      { path: 'ucp/adapter-registry', name: 'UcpAdapterRegistry', component: () => import('@/views/ucp/AdapterRegistryView.vue'), meta: { label: '适配器注册', menuCode: 'ucp.systems', hideInMenu: true } },
      { path: 'ucp/api-templates', name: 'UcpApiTemplates', component: () => import('@/views/ucp/ApiTemplateLibrary.vue'), meta: { label: 'API 模板库', menuCode: 'ucp.systems', hideInMenu: true } },
      { path: 'ucp/topology', name: 'UcpTopology', component: () => import('@/views/ucp/TopologyView.vue'), meta: { label: '依赖拓扑', menuCode: 'ucp.assets', hideInMenu: true } },
      { path: 'ucp/sla', name: 'UcpSla', component: () => import('@/views/ucp/SlaConfigView.vue'), meta: { label: 'SLA 管理', menuCode: 'ucp.assets', hideInMenu: true } },
      { path: 'ucp/changes', name: 'UcpChanges', component: () => import('@/views/ucp/ChangeManagementView.vue'), meta: { label: '变更管理', menuCode: 'ucp.assets', hideInMenu: true } },
      { path: 'ucp/master-data', name: 'UcpMasterData', component: () => import('@/views/ucp/MasterDataView.vue'), meta: { label: '主数据治理', menuCode: 'ucp.assets', requiredMenuCode: 'ucp.governance', hideInMenu: true } },
      { path: 'ucp/diff', name: 'UcpDiff', component: () => import('@/views/ucp/DiffJobView.vue'), meta: { label: '差异检测', menuCode: 'ucp.assets', requiredMenuCode: 'ucp.governance', hideInMenu: true } },
      { path: 'ucp/quality', name: 'UcpQuality', component: () => import('@/views/ucp/QualityRuleView.vue'), meta: { label: '质量规则', menuCode: 'ucp.assets', requiredMenuCode: 'ucp.governance', hideInMenu: true } },
      { path: 'ucp/conflicts', name: 'UcpConflicts', component: () => import('@/views/ucp/ConflictWorkbench.vue'), meta: { label: '冲突工作台', menuCode: 'ucp.assets', requiredMenuCode: 'ucp.governance', hideInMenu: true } },
      { path: 'ucp/governance', name: 'UcpGovernance', component: () => import('@/views/ucp/GovernanceTaskView.vue'), meta: { label: '治理任务', menuCode: 'ucp.assets', requiredMenuCode: 'ucp.governance', hideInMenu: true } },
      {
        path: 'datasource/datasets',
        name: 'DatasourceDatasets',
        component: () => import('@/views/datasource/Datasets.vue'),
        meta: { label: '表间关联', menuCode: 'datasource.datasets' },
      },
      {
        path: 'datasource/datasets/:id',
        name: 'DatasetEdit',
        component: () => import('@/views/datasource/DatasetEdit.vue'),
        meta: { label: '数据集设计', menuCode: 'datasource.datasets' },
      },
      {
        path: 'data/view',
        name: 'DataView',
        component: () => import('@/views/data/DataView.vue'),
        meta: { label: '数据视图', menuCode: 'data.view' },
      },
      {
        path: 'data/:table',
        name: 'DataTable',
        component: () => import('@/views/data/DataTableView.vue'),
        meta: { label: '数据表' },
      },
      {
        path: 'report/list',
        name: 'ReportList',
        component: () => import('@/views/report/ReportList.vue'),
        meta: { label: '报表管理', menuCode: 'report.list', hideAside: true },
      },
      {
        path: 'report/designer/:id',
        name: 'ReportDesigner',
        component: () => import('@/views/report/ReportDesigner.vue'),
        meta: { label: '报表设计', menuCode: 'report.list', hideAside: true },
      },
      {
        path: 'report/run/:id',
        name: 'ReportRun',
        component: () => import('@/views/report/ReportRun.vue'),
        meta: { label: '查看报表', menuCode: 'report.list', hideAside: true },
      },
      {
        path: 'tools/allocation-designer/:id',
        name: 'AllocationSchemeDesigner',
        component: () => import('@/views/tools/AllocationSchemeDesigner.vue'),
        meta: { label: '分摊方案配置', menuCode: 'tools.cost_allocation', hideAside: true },
      },
      {
        path: 'tools/cost-allocation',
        name: 'CostAllocation',
        component: () => import('@/views/tools/CostAllocation.vue'),
        meta: { label: '成本分摊', menuCode: 'tools.cost_allocation' },
      },
      {
        path: 'tools/center',
        name: 'ToolsCenter',
        component: () => import('@/views/tools/ToolCenter.vue'),
        meta: { label: '工具中心', menuCode: 'tools.center' },
      },
      {
        path: 'tools/table-merge',
        name: 'TableMerge',
        component: () => import('@/views/tools/TableMerge.vue'),
        meta: { label: '表格归集', menuCode: 'table_tools' },
      },
      {
        path: 'tools/table-merge/new',
        name: 'TableMergeNew',
        component: () => import('@/views/tools/TableMerge.vue'),
        meta: { label: '新建归集模板', menuCode: 'table_tools', hideInMenu: true, hideAside: true },
      },
      {
        path: 'tools/table-merge/:id/edit',
        name: 'TableMergeEdit',
        component: () => import('@/views/tools/TableMerge.vue'),
        meta: { label: '编辑归集模板', menuCode: 'table_tools', hideInMenu: true, hideAside: true },
      },
      {
        path: 'tools/table-merge/:id/mapping',
        name: 'TableMergeMapping',
        component: () => import('@/views/tools/TableMerge.vue'),
        meta: { label: '新增源映射', menuCode: 'table_tools', hideInMenu: true, hideAside: true },
      },
      {
        path: 'tools/table-merge/:id/merge',
        name: 'TableMergeRun',
        component: () => import('@/views/tools/TableMerge.vue'),
        meta: { label: '执行表格归集', menuCode: 'table_tools', hideInMenu: true, hideAside: true },
      },
      {
        path: 'tools/compensation-calc',
        name: 'CompensationCalc',
        component: () => import('@/views/tools/CompensationCalc.vue'),
        meta: { label: '补偿金计算', menuCode: 'tools.compensation_calc' },
      },
      {
        path: 'tools/income-certificate',
        name: 'IncomeCertificate',
        component: () => import('@/views/tools/IncomeCertificate.vue'),
        meta: { label: '证明开具', menuCode: 'tools.income_certificate' },
      },
      {
        path: 'cost-allocation-system',
        name: 'CostAllocationSystemEntry',
        component: () => import('@/views/costAllocation/Entry.vue'),
        meta: { label: '成本分摊系统入口', menuCode: 'cost_allocation.app', entryType: 'app' },
      },
      {
        path: 'cost-allocation-system/admin',
        name: 'CostAllocationSystemAdminEntry',
        component: () => import('@/views/costAllocation/Entry.vue'),
        meta: { label: '成本分摊后台入口', menuCode: 'cost_allocation.admin', entryType: 'admin' },
      },
      // ==================== 数据仓库 ====================
      {
        path: 'warehouse',
        name: 'Warehouse',
        component: () => import('@/views/warehouse/WarehouseHome.vue'),
        meta: { label: '数据仓库', menuCode: 'warehouse' },
      },
      {
        path: 'warehouse/assets',
        name: 'WarehouseAssets',
        component: () => import('@/views/warehouse/WarehouseAssets.vue'),
        meta: { label: '数据资产', menuCode: 'warehouse.assets' },
      },
      {
        path: 'warehouse/standard-fields',
        name: 'WarehouseStandardFields',
        component: () => import('@/views/warehouse/WarehouseStandardFields.vue'),
        meta: { label: '标准字段目录', menuCode: 'warehouse.standard_fields.catalog' },
      },
      {
        path: 'warehouse/assets/:tableName',
        name: 'WarehouseAssetDetail',
        component: () => import('@/views/warehouse/WarehouseAssetDetail.vue'),
        meta: { label: '资产详情', menuCode: 'warehouse.assets' },
      },
      {
        path: 'warehouse/assets/:table/columns',
        name: 'WarehouseAssetColumns',
        component: () => import('@/views/warehouse/WarehouseAssetColumns.vue'),
        meta: { label: '字段管理', menuCode: 'warehouse.assets' },
      },
      {
        path: 'warehouse/modeling',
        name: 'WarehouseModeling',
        component: () => import('@/views/warehouse/WarehouseModeling.vue'),
        meta: { label: '数据建模', menuCode: 'warehouse.modeling' },
      },
      {
        path: 'warehouse/cost-center-mapping',
        name: 'WarehouseCostCenterMapping',
        component: () => import('@/views/warehouse/CostCenterMappingWorkspace.vue'),
        meta: { label: '成本中心映射', menuCode: 'warehouse.modeling', hideAside: true },
      },
      {
        path: 'warehouse/modeling/quick/:id?',
        name: 'WarehouseModelingQuick',
        component: () => import('@/views/warehouse/WarehouseModelingQuick.vue'),
        meta: { label: '快速关联', menuCode: 'warehouse.modeling' },
      },
      {
        path: 'warehouse/modeling/visual/:id?',
        name: 'WarehouseModelingVisual',
        component: () => import('@/views/warehouse/WarehouseModelingVisual.vue'),
        meta: { label: '可视化建模', menuCode: 'warehouse.modeling', hideAside: true },
      },
      {
        path: 'warehouse/data-recipe',
        name: 'WarehouseDataRecipe',
        component: () => import('@/views/warehouse/WarehouseDataRecipe.vue'),
        meta: { label: '数据清洗', menuCode: 'warehouse.cleaning' },
      },
      {
        path: 'warehouse/snapshots',
        name: 'WarehouseSnapshots',
        component: () => import('@/views/warehouse/WarehouseSnapshots.vue'),
        meta: { label: '快照管理', menuCode: 'warehouse.modeling' },
      },
      {
        path: 'warehouse/scd',
        name: 'WarehouseScd',
        component: () => import('@/views/warehouse/WarehouseScd.vue'),
        meta: { label: 'SCD 拉链', menuCode: 'warehouse.modeling' },
      },
      {
        path: 'warehouse/service',
        name: 'WarehouseDataService',
        component: () => import('@/views/warehouse/WarehouseDataService.vue'),
        meta: { label: '数据服务', menuCode: 'warehouse.service' },
      },
      {
        path: 'warehouse/ads',
        redirect: '/warehouse/service',
      },
      {
        path: 'warehouse/metrics',
        name: 'WarehouseMetrics',
        component: () => import('@/views/warehouse/WarehouseMetrics.vue'),
        meta: { label: '指标管理', menuCode: 'warehouse.metrics' },
      },
      {
        path: 'warehouse/dimensions',
        name: 'WarehouseDimension',
        component: () => import('@/views/warehouse/WarehouseDimension.vue'),
        meta: { label: '维度管理', menuCode: 'warehouse.dimensions' },
      },
      {
        path: 'warehouse/dws-aggregates',
        name: 'WarehouseDwsAggregate',
        component: () => import('@/views/warehouse/WarehouseDwsAggregate.vue'),
        meta: { label: 'DWS 聚合', menuCode: 'warehouse.dws_aggregates' },
      },
      {
        path: 'warehouse/governance',
        name: 'WarehouseGovernance',
        component: () => import('@/views/warehouse/WarehouseGovernance.vue'),
        meta: { label: '数据治理', menuCode: 'warehouse.governance' },
      },
      {
        path: 'warehouse/lineage',
        name: 'WarehouseLineage',
        component: () => import('@/views/warehouse/WarehouseLineage.vue'),
        meta: { label: '数据血缘', menuCode: 'warehouse.governance' },
      },
      {
        path: 'warehouse/quality',
        name: 'WarehouseQuality',
        component: () => import('@/views/warehouse/WarehouseQuality.vue'),
        meta: { label: '数据质量', menuCode: 'warehouse.governance' },
      },
      {
        path: 'warehouse/monitor',
        name: 'WarehouseMonitor',
        component: () => import('@/views/warehouse/WarehouseMonitor.vue'),
        meta: { label: '执行监控', menuCode: 'warehouse.governance' },
      },
      {
        path: 'warehouse/impact',
        name: 'WarehouseImpact',
        component: () => import('@/views/warehouse/WarehouseImpact.vue'),
        meta: { label: '影响分析', menuCode: 'warehouse.impact' },
      },
      {
        path: 'warehouse/automation',
        name: 'WarehouseAutomation',
        component: () => import('@/views/warehouse/WarehouseAutomation.vue'),
        meta: { label: '自动化配置', menuCode: 'warehouse.automation' },
      },
      {
        path: 'automation/rules',
        name: 'AutomationRuleList',
        component: () => import('@/views/automation/AutomationRuleList.vue'),
        meta: { label: '自动通知', menuCode: 'automation.rules' },
      },
      {
        path: 'automation/rules/create',
        name: 'AutomationRuleCreate',
        component: () => import('@/views/automation/AutomationRuleEditor.vue'),
        meta: { label: '新建通知', menuCode: 'automation.rules', hideAside: true },
      },
      {
        path: 'automation/rules/:id',
        name: 'AutomationRuleEdit',
        component: () => import('@/views/automation/AutomationRuleEditor.vue'),
        meta: { label: '编辑通知', menuCode: 'automation.rules', hideAside: true },
      },
      {
        path: 'automation/executions',
        name: 'AutomationExecutions',
        component: () => import('@/views/automation/AutomationExecutions.vue'),
        meta: { label: '通知记录', menuCode: 'automation.rules' },
      },
    ],
  },
  {
    path: '/performance/settings',
    component: () => import('@/layouts/PerformanceAdminLayout.vue'),
    meta: {
      requiresPerformanceSettingsAccess: true,
    },
    children: [
      {
        path: '',
        name: 'PerformanceSettings',
        redirect: { name: 'PerformanceCycles' },
        meta: { label: '绩效后台设置' },
      },
      {
        path: 'cycles',
        name: 'PerformanceCycles',
        component: () => import('@/views/performance/CycleManagement.vue'),
        meta: { label: '周期与项目' },
      },
      {
        path: 'cycles/:cycleId/hrbp-auth',
        name: 'PerformanceCycleHrbpPermissions',
        component: () => import('@/views/performance/CycleHrbpPermissionManagement.vue'),
        meta: { label: 'HRBP 权限管理' },
      },
      {
        path: 'cycles/:cycleId/people-and-departments',
        name: 'PerformanceCyclePeopleDepartment',
        component: () => import('@/views/performance/PerformanceCyclePeopleDepartment.vue'),
        meta: { label: '人员与部门列表' },
      },
      {
        path: 'cycles/:cycleId/focus-people',
        name: 'PerformanceCycleFocusPeople',
        component: () => import('@/views/performance/FocusPeopleManagement.vue'),
        meta: { label: '人员组管理' },
      },
      {
        path: 'cycles/:cycleId/review-relation-manage',
        name: 'PerformanceCycleReviewRelationManagement',
        component: () => import('@/views/performance/CycleReviewRelationManagement.vue'),
        meta: { label: '评估关系管理', hideAside: true, requiredPerformancePermission: 'performance.cycles.manage' },
      },
      {
        path: 'cycles/:cycleId/focus-people/create',
        name: 'PerformanceCycleFocusPeopleCreate',
        component: () => import('@/views/performance/FocusPeopleGroupCreate.vue'),
        meta: { label: '新建人员组' },
      },
      {
        path: 'cycles/:cycleId/focus-people/:groupId/edit',
        name: 'PerformanceCycleFocusPeopleEdit',
        component: () => import('@/views/performance/FocusPeopleGroupCreate.vue'),
        meta: { label: '编辑人员组' },
      },
      {
        path: 'cycles/:cycleId/focus-people/:groupId/management',
        name: 'PerformanceCycleFocusPeopleManagementDetail',
        component: () => import('@/views/performance/FocusGroupManagementDetail.vue'),
        meta: { label: '人员组管理', hideAside: true },
      },
      {
        path: 'cycles/:cycleId/activity-focus-people/:groupId',
        name: 'PerformanceActivityFocusPeopleDetail',
        component: () => import('@/views/performance/FocusGroupManagementDetail.vue'),
        meta: { label: '人员组管理', hideAside: true },
      },
      {
        path: 'templates',
        name: 'PerformanceTemplates',
        component: () => import('@/views/performance/PerformanceTemplateManagement.vue'),
        meta: { label: '绩效模板' },
      },
      {
        path: 'templates/create',
        name: 'PerformanceTemplateCreate',
        component: () => import('@/views/performance/PerformanceTemplateCreate.vue'),
        meta: { label: '绩效模板' },
      },
      {
        path: 'metric-management/library',
        name: 'PerformanceMetricLibrary',
        component: () => import('@/views/performance/PerformanceMetricLibrary.vue'),
        meta: { label: '指标库' },
      },
      {
        path: 'metric-management/templates',
        name: 'PerformanceMetricTemplates',
        component: () => import('@/views/performance/MetricTemplateManagement.vue'),
        meta: { label: '指标模板' },
      },
      {
        path: 'metric-management/templates/:templateId',
        name: 'PerformanceMetricTemplateDetail',
        component: () => import('@/views/performance/MetricTemplateDetail.vue'),
        meta: { label: '编辑指标模板', hideAside: true },
      },
      {
        path: 'evaluation-questions',
        name: 'ReviewQuestionManagement',
        component: () => import('@/views/performance/ReviewQuestionManagement.vue'),
        meta: { label: '评估题管理' },
      },
      {
        path: 'permissions/roles',
        name: 'PerformancePermissionRoles',
        component: () => import('@/views/performance/PerformanceRoleConfiguration.vue'),
        meta: { label: '角色配置' },
      },
      {
        path: 'permissions/roles/:roleId(\\d+)',
        name: 'PerformancePermissionRoleDetail',
        component: () => import('@/views/performance/PerformanceRoleDetail.vue'),
        meta: { label: '角色配置' },
      },
      {
        path: 'permissions/roles/:roleId/edit',
        name: 'PerformancePermissionRoleEdit',
        component: () => import('@/views/performance/PerformanceRoleCreate.vue'),
        meta: { label: '编辑角色', hideAside: true },
      },
      {
        path: 'permissions/roles/create',
        name: 'PerformancePermissionRoleCreate',
        component: () => import('@/views/performance/PerformanceRoleCreate.vue'),
        meta: { label: '新建角色', hideAside: true },
      },
      {
        path: 'permissions/authorization',
        name: 'PerformancePermissionAuthorization',
        component: () => import('@/views/performance/PerformanceAuthorizationConfiguration.vue'),
        meta: { label: '授权配置' },
      },
      {
        path: 'permissions/other',
        name: 'PerformancePermissionOther',
        component: () => import('@/views/performance/OtherPermissionSettings.vue'),
        meta: { label: '其他权限设置' },
      },
      {
        path: 'permissions/subject-visibility',
        name: 'PerformancePermissionSubjectVisibility',
        component: () => import('@/views/performance/SubjectVisibilitySettings.vue'),
        meta: { label: '被评估人信息可见性设置' },
      },
      {
        path: 'system/assessment-method',
        name: 'PerformanceSystemAssessmentMethod',
        component: () => import('@/views/performance/AssessmentMethodSettings.vue'),
        meta: { label: '考核方式设置' },
      },
      {
        path: 'system/notifications',
        name: 'PerformanceSystemNotifications',
        component: () => import('@/views/performance/NotificationSettings.vue'),
        meta: { label: '通知设置' },
      },
      {
        path: 'system/workbench',
        name: 'PerformanceSystemWorkbench',
        component: () => import('@/views/performance/WorkbenchSettings.vue'),
        props: { section: 'system', title: '工作台设置' },
        meta: { label: '工作台设置' },
      },
      {
        path: 'system/copy',
        name: 'PerformanceSystemCopy',
        component: () => import('@/views/performance/Settings.vue'),
        props: { section: 'system', title: '字段设置' },
        meta: { label: '字段设置' },
      },
      {
        path: 'system/other',
        name: 'PerformanceSystemOther',
        component: () => import('@/views/performance/OtherSettings.vue'),
        meta: { label: '其他设置' },
      },
      {
        path: 'evaluation-questions/tagged-fill-in-questions',
        name: 'TaggedFillQuestionManagement',
        component: () => import('@/views/performance/TagFillQuestionManagement.vue'),
        meta: { label: '标签型填写题' },
      },
      {
        path: 'evaluation-questions/tagged-fill-in-questions/create',
        name: 'TaggedFillQuestionCreate',
        component: () => import('@/views/performance/TagFillQuestionPage.vue'),
        meta: { label: '新建标签型填写题' },
      },
      {
        path: 'evaluation-questions/tagged-fill-in-questions/:id',
        name: 'TaggedFillQuestionEdit',
        component: () => import('@/views/performance/TagFillQuestionPage.vue'),
        meta: { label: '编辑标签型填写题' },
      },
      {
        path: 'evaluation-questions/create',
        name: 'ReviewQuestionCreate',
        component: () => import('@/views/performance/ReviewQuestionCreatePage.vue'),
        meta: { label: '新建评估题' },
      },
      {
        path: 'evaluation-questions/:id/edit',
        name: 'ReviewQuestionEdit',
        component: () => import('@/views/performance/ReviewQuestionCreatePage.vue'),
        meta: { label: '编辑评估题' },
      },
      {
        path: 'evaluation-questions/review-rules/create',
        name: 'ReviewRuleCreate',
        component: () => import('@/views/performance/ReviewRuleCreatePage.vue'),
        meta: { label: '新建评估规则' },
      },
      {
        path: 'evaluation-questions/review-rules/:id',
        name: 'ReviewRuleEdit',
        component: () => import('@/views/performance/ReviewRuleCreatePage.vue'),
        meta: { label: '编辑评估规则' },
      },
      {
        path: 'cycles/:cycleId/projects/new',
        name: 'PerformanceProjectCreate',
        component: () => import('@/views/performance/PerformanceProjectSettingsPage.vue'),
        meta: { label: '新建项目' },
      },
      {
        path: 'cycles/:cycleId/projects/:id/edit',
        name: 'PerformanceProjectEdit',
        component: () => import('@/views/performance/PerformanceProjectSettingsPage.vue'),
        meta: { label: '项目设置' },
      },
      {
        path: 'cycles/new',
        name: 'PerformanceCycleCreate',
        component: () => import('@/views/performance/CycleManagement.vue'),
        meta: { label: '新建周期' },
      },
      {
        path: 'cycles/:id/edit',
        name: 'PerformanceCycleEdit',
        component: () => import('@/views/performance/CycleManagement.vue'),
        meta: { label: '编辑周期' },
      },
    ],
  },
    {
      path: '/performance/project-management/reminder',
      name: 'PerformanceProjectReminder',
      component: () => import('@/views/performance/ProjectManagementReminder.vue'),
      meta: { label: '催办任务', menuCode: null, hideAside: true, fullScreenWorkspace: true },
    },
    {
      path: '/performance/project-management/authorization-records',
      name: 'PerformanceAuthorizationRecords',
      component: () => import('@/views/performance/ProjectAuthorizationRecords.vue'),
      meta: { label: '授权及转交记录', menuCode: null, hideAside: true, fullScreenWorkspace: true },
    },
    {
      path: '/performance/project-management/calibration-authorization',
      name: 'PerformanceCalibrationAuthorization',
      component: () => import('@/views/performance/ProjectCalibrationAuthorization.vue'),
      meta: { label: '校准任务授权', menuCode: null, hideAside: true, fullScreenWorkspace: true },
    },
    {
      path: '/performance/reminder-placeholder',
      name: 'PerformanceReminderPlaceholder',
      component: () => import('@/views/performance/PerformanceReminderPlaceholder.vue'),
      meta: { label: '催办任务', menuCode: null, hideAside: true },
    },
    {
      path: '/performance/review/self-summary',
      name: 'PerformanceSelfSummary',
      component: () => import('@/views/performance/SelfSummaryTask.vue'),
      meta: { label: '填写工作总结', menuCode: null, hideAside: true, fullScreenWorkspace: true },
    },
    {
      path: '/performance/review/template-task',
      name: 'PerformanceTemplateTaskStandalone',
      component: () => import('@/views/performance/SelfSummaryTask.vue'),
      props: { taskKind: 'evaluation' },
      meta: { label: '绩效任务', menuCode: null, hideAside: true, fullScreenWorkspace: true },
    },
    {
      path: '/performance',
    component: () => import('@/layouts/PerformanceLayout.vue'),
    meta: { menuCode: 'performance.app' },
    children: [
      {
        path: '',
        redirect: '/performance/workbench',
      },
      {
        path: 'workbench',
        name: 'PerformanceWorkbench',
        component: () => import('@/views/performance/Workbench.vue'),
        meta: { label: '绩效工作台', menuCode: 'performance.app' },
      },
      {
        path: 'review',
        name: 'PerformanceReview',
        component: () => import('@/views/performance/Review.vue'),
        meta: { label: '绩效评估', menuCode: 'performance.app' },
      },
      {
        path: 'review/reference-detail',
        name: 'PerformanceReferenceDetail',
        component: () => import('@/views/performance/PerformanceReferenceDetail.vue'),
        meta: { label: '绩效详情', hideAside: true },
      },
      {
        path: 'projects',
        name: 'PerformanceProjects',
        component: () => import('@/views/performance/Projects.vue'),
        meta: { label: '项目管理', menuCode: 'performance.app' },
      },
      {
        path: 'project-management',
        name: 'PerformanceProjectManagement',
        component: () => import('@/views/performance/ProjectManagement.vue'),
        meta: { label: '项目管理', menuCode: 'performance.app' },
      },

    ],
  },
  {
    path: '/people',
    component: () => import('@/layouts/PeopleLayout.vue'),
    meta: { label: '创梦人力', menuCode: 'people.app' },
    children: [
      {
        path: '',
        redirect: '/people/overview',
      },
      {
        path: 'overview',
        name: 'PeopleOverview',
        component: () => import('@/views/master-data/PeopleRoster.vue'),
        meta: { label: '人员信息', menuCode: 'people.app' },
      },
      {
        path: 'organization',
        name: 'PeopleOrganization',
        component: () => import('@/views/master-data/Organization.vue'),
        meta: { label: '组织', menuCode: 'people.organization' },
      },
      {
        path: 'cost-center',
        name: 'PeopleCostCenter',
        component: () => import('@/views/master-data/CostCenter.vue'),
        meta: { label: '成本中心', menuCode: 'people.cost_center' },
      },
      {
        path: 'salary/allocation-result',
        name: 'SalaryAllocationResult',
        component: () => import('@/views/salary/AllocationResult.vue'),
        meta: { label: '分摊结果', menuCode: 'people.salary.allocation_result' },
      },
      {
        path: 'salary/payroll-result',
        name: 'SalaryPayrollResult',
        component: () => import('@/views/salary/PayrollResult.vue'),
        meta: { label: '薪资结果', menuCode: 'people.salary.payroll_result' },
      },
    ],
  },
  {
    path: '/people/settings',
    component: () => import('@/layouts/PeopleAdminLayout.vue'),
    meta: { label: '创梦人力后台', requiresPeopleAdmin: true },
    children: [
      {
        path: '',
        redirect: '/people/settings/master-data',
      },
      {
        path: 'master-data',
        name: 'PeopleAdminMasterData',
        component: () => import('@/views/system/MasterDataEntities.vue'),
        meta: { label: '主数据定义', menuCode: 'system.master_entities' },
      },
      {
        path: 'field-settings',
        name: 'PeopleAdminFieldSettings',
        component: () => import('@/views/warehouse/WarehouseStandardFields.vue'),
        meta: { label: '字段设置', menuCode: 'warehouse.standard_fields.catalog' },
      },
      {
        path: 'field-categories',
        name: 'PeopleAdminFieldCategories',
        component: () => import('@/views/system/FieldCategory.vue'),
        meta: { label: '字段分类', menuCode: 'system.field_categories' },
      },
      {
        path: 'form-config',
        name: 'PeopleAdminFormConfig',
        component: () => import('@/views/warehouse/FormConfig.vue'),
        meta: { label: '表单配置', menuCode: 'people.admin.form_config' },
      },
    ],
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: '/home',
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.onError((error, to) => {
  if (/Failed to fetch dynamically imported module|Unable to preload CSS|Load failed/.test(error.message)) {
    window.location.href = to.fullPath
  }
})

router.beforeEach(async (to, from) => {
  if (employeeSwitchSession.value && to.meta.requiresPerformanceSettingsAccess) return performanceHome
  const referenceDetail = to.name === 'PerformanceReferenceDetail'
  if (from === START_LOCATION && (to.meta.requiresPerformanceSettingsAccess || referenceDetail) && to.hash.startsWith(SETTINGS_SESSION_HASH) && !hasTabSession()) {
    const redirect = referenceDetail ? to.fullPath.split('#')[0] : to.path
    setToken(null, 'performance')
    const session = await receiveSettingsSession(to.hash)
    if (!session) return { path: performanceEntry, query: { redirect }, replace: true }
    setToken(session.token, session.app)
    return { path: to.path, query: referenceDetail ? to.query : {}, replace: true }
  }
  if (employeeSwitchSession.value && !to.path.startsWith('/performance/')) {
    const previous = employeeSwitchSession.value
    clearEmployeeSwitch()
    try { await identitySwitchApi.end(previous.session_id) } catch {}
  }
  if (to.name === 'PerformanceFeishuEntry' && to.query.from !== 'portal' && !getPerformanceToken()) useUserStore().reset('performance')
  if (to.meta.public) return true

  const userStore = useUserStore()
  const isPerformance = to.path.startsWith('/performance/')
  const entry = { path: performanceEntry, query: { redirect: performanceReturnPath(to.fullPath) } }
  function checkSettings(context: Awaited<ReturnType<typeof performanceApi.getAccessContext>>) {
    if (canAccessSettingsPage(context, String(to.name))) return true
    const home = settingsHome(context)
    return home ? { name: home, replace: true } : getPerformanceToken() ? performanceHome : { name: 'Home' }
  }
  if (getPerformanceToken()) {
    if (!isPerformance) return performanceHome
    try {
      if (to.meta.requiresPerformanceSettingsAccess) return checkSettings(await userStore.refreshPerformance())
      const context = userStore.performanceContext || await userStore.refreshPerformance()
      const requirement = to.meta.requiredMenuCode || to.meta.menuCode
      if (typeof requirement === 'string' && !context.portal_entry_permissions.includes(requirement)) {
        return requirement === 'performance.app' ? entry : performanceHome
      }
      return true
    } catch {
      return entry
    }
  }
  if (isPerformance && to.query.open_in_browser === 'true') return entry
  const token = getToken()

  if (!token) {
    return { name: 'Login', query: { redirect: to.fullPath } }
  }

  // 已有 token 但 store 是空的（刷新后），先拉一次 me
  if (!userStore.isLoggedIn) {
    const me = await userStore.refresh()
    if (!me) {
      return { name: 'Login', query: { redirect: to.fullPath } }
    }
  }

  if (isPerformance && userStore.canEnterPerformanceIndependently) {
    return { path: performanceEntry, query: { ...entry.query, from: 'portal' } }
  }

  // 菜单级权限校验：requiredMenuCode 优先，menuCode 兜底
  const menuCodes = userStore.menus.map(m => m.code)
  const requiredCode = to.meta.requiredMenuCode as string | null | undefined
  const code = to.meta.menuCode as string | null | undefined
  const isSelfSummaryTask = to.name === 'PerformanceSelfSummary'
  if (requiredCode && !isSelfSummaryTask) {
    if (!menuCodes.includes(requiredCode)) return { name: 'Home' }
  } else if (code && !isSelfSummaryTask) {
    if (!menuCodes.includes(code)) return { name: 'Home' }
  }

  if (to.meta.requiresPerformanceSettingsAccess) {
    try {
      const context = await performanceApi.getAccessContext()
      if (getToken() !== token) return { name: 'Home' }
      userStore.performanceContext = context
      return checkSettings(context)
    } catch {
      return { name: 'Home' }
    }
  }

  if (to.meta.requiresPeopleAdmin && !menuCodes.includes('people.admin')) {
    return { name: 'Home' }
  }

  return true
})

// 按路由归属设置页签标题：绩效/人力应用与其后台菜单名一致，其余为 Portal 平台标题（始终覆盖，避免切换系统后残留）
router.afterEach((to) => {
  document.title = resolvePageTitle(to)
})

window.addEventListener('storage', event => {
  if ((event.key === PORTAL_TOKEN_KEY || event.key === null) && !hasTabSession()) window.location.reload()
})

setUnauthorizedHandler(standalone => {
  useUserStore().clearIdentity()
  const route = router.currentRoute.value
  if (standalone) {
    if (!route.meta.public) void router.replace({ path: performanceEntry, query: { redirect: performanceReturnPath(route.fullPath) } })
  } else if (route.name !== 'Login') {
    void router.push({ name: 'Login' })
  }
})

export default router
