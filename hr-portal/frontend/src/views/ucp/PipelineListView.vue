<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { pipelineTemplateApi, ucpApi } from '@/api/ucp'
import { useUserStore } from '@/stores/user'
import { formatDateTime } from '@/utils/datetime'
import PermissionButton from '@/components/PermissionButton.vue'
import { Plus } from '@element-plus/icons-vue'
import PerformanceListPage from '@/components/performance/PerformanceListPage.vue'
import PerformanceListToolbar from '@/components/performance/PerformanceListToolbar.vue'
import PerformancePermissionButton from '@/components/performance/PerformancePermissionButton.vue'
import PerformanceFilterPopover from '@/components/performance/PerformanceFilterPopover.vue'
import PerformanceFilterField from '@/components/performance/PerformanceFilterField.vue'
import PerformanceFilterActions from '@/components/performance/PerformanceFilterActions.vue'
import { usePerformanceFilterDraft } from '@/composables/usePerformanceFilterDraft'
import UiPagination from '@/components/ui/UiPagination.vue'
import UiTable, { type UiTableColumn } from '@/components/ui/UiTable.vue'
import UiTag from '@/components/ui/UiTag.vue'
import { runStatus, triggerKind, triggerLabel, triggers } from './pipelineDisplay'

const router = useRouter()
const user = useUserStore()
const canView = (code: string) => user.menus.some(menu => menu.code === code)
const items = ref<any[]>([])
const loading = ref(false)
const page = ref(1)
const pageSize = ref(20)
const keyword = ref('')
const filterAnchor = ref<HTMLElement | null>(null)
const { applied, draft, activeCount, open, confirm, cancel, clear } = usePerformanceFilterDraft<Record<string, string[]>>(() => ({ trigger: [], status: [] }))
const statusOptions = [{ value: '1', label: '启用' }, { value: '2', label: '禁用' }, { value: 'template', label: '已保存' }]

function toggleFilter(anchor?: HTMLElement) {
  if (filterAnchor.value) return closeFilter()
  if (!anchor) return
  open()
  filterAnchor.value = anchor
}

function closeFilter(apply = false) {
  if (apply) confirm()
  else cancel()
  filterAnchor.value = null
}

const runningId = ref<number | null>(null)
const columns: UiTableColumn[] = [
  { key: 'pipeline_name', label: '流程名称', minWidth: 160, fill: true },
  { key: 'plans', label: '调度计划', minWidth: 190, fitContent: true },
  { key: 'started_at', label: '最近执行时间', minWidth: 260, fitContent: true },
  { key: 'run', label: '执行结果', width: 104 },
  { key: 'updated_at', label: '配置更新时间', width: 184 },
  { key: 'actions', label: '操作', width: 204, fixed: 'right' },
]
const filtered = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  const { trigger: [trigger], status: [status] } = applied.value
  return items.value.filter(row => (!trigger || row.kinds.includes(trigger))
    && (!status || (row.template ? 'template' : String(row.status)) === status)
    && `${row.pipeline_name} ${row.pipeline_code}`.toLowerCase().includes(kw))
})
const rows = computed(() => filtered.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
watch([keyword, applied, pageSize], () => { page.value = 1 })

async function loadList() {
  loading.value = true
  try {
    const [configs, templates, bindings, summaries] = await Promise.all([
      ucpApi.pipelines(), pipelineTemplateApi.list({ limit: 200 }),
      canView('ucp.events') ? ucpApi.pipelineTriggers() : null,
      canView('ucp.executions') ? ucpApi.executionSummaries() : [],
    ])
    const runs = new Map(summaries.map(run => [run.pipeline_code, run]))
    const sources = [...configs.items, ...templates.map(t => ({
      id: -t.id, pipeline_code: t.template_code, pipeline_name: t.name, updated_at: t.updated_at,
      trigger_type: '', status: 1,
    }))]
    items.value = sources.filter(p => p.pipeline_code !== 'COST_ALLOCATION_LOCKED_INGEST').map(p => {
      const plans = bindings?.items.filter(t => t.pipeline_template_code === p.pipeline_code) || []
      const kinds = plans.map(t => triggerKind(t.trigger_type))
      if (!kinds.length && p.trigger_type) kinds.push(triggerKind(p.trigger_type))
      return { ...p, template: p.id < 0, plans, kinds, run: runs.get(p.pipeline_code) }
    }).sort((a, b) => (b.updated_at || '').localeCompare(a.updated_at || ''))
    page.value = Math.min(page.value, Math.ceil(filtered.value.length / pageSize.value) || 1)
  } catch (e: any) {
    ElMessage.error('加载流程编排列表失败: ' + (e?.message || e))
  } finally {
    loading.value = false
  }
}

function openDesigner(code?: string) {
  router.push({ name: 'UcpPipelineDesigner', query: code ? { code } : {} })
}

async function runPipeline(row: any) {
  try {
    await ElMessageBox.confirm(`确认手动执行流水线「${row.pipeline_name || row.pipeline_code}」？`, '提示', { type: 'info' })
    runningId.value = row.id
    const result = await ucpApi.runPipeline(row.pipeline_code, { dry_run: false })
    ElMessage.success(`流水线已触发，执行 ID: ${result.pipeline_run_id}`)
    await loadList()
  } catch (e: any) {
    if (e !== 'cancel') ElMessage.error('执行失败: ' + (e?.response?.data?.detail || e?.message || e))
  } finally {
    runningId.value = null
  }
}

async function toggleStatus(row: any) {
  const newStatus = row.status === 1 ? 2 : 1
  try {
    await ElMessageBox.confirm(`确认${newStatus === 1 ? '启用' : '禁用'}流水线「${row.pipeline_name || row.pipeline_code}」？`, '提示', { type: 'warning' })
    await ucpApi.togglePipeline(row.id, newStatus)
    ElMessage.success('操作成功')
    loadList()
  } catch (e: any) {
    if (e !== 'cancel') ElMessage.error('操作失败: ' + (e?.message || e))
  }
}

async function deletePipeline(row: any) {
  try {
    await ElMessageBox.confirm(`确认删除流水线「${row.pipeline_name || row.pipeline_code}」？此操作不可恢复。`, '确认删除', { type: 'warning' })
    if (row.template) await pipelineTemplateApi.remove(row.pipeline_code)
    else await ucpApi.deletePipeline(row.id)
    ElMessage.success('删除成功')
    loadList()
  } catch (e: any) {
    if (e !== 'cancel') ElMessage.error('删除失败: ' + (e?.message || e))
  }
}

onMounted(loadList)
</script>

<template>
  <PerformanceListPage class="pipeline-list" title="流程编排">
    <PerformanceListToolbar
      v-model:keyword="keyword"
      search-placeholder="搜索流程名称或编码"
      search-aria-label="搜索流程名称或编码"
      :filter-active="activeCount > 0"
      :filter-count="activeCount"
      @filter="toggleFilter"
    >
      <template #left>
        <PerformancePermissionButton :allowed="user.hasOp('ucp.pipelines', 'C')" op="C" variant="primary" @click="openDesigner()">
          <el-icon><Plus /></el-icon><span>新建</span>
        </PerformancePermissionButton>
      </template>
    </PerformanceListToolbar>
    <PerformanceFilterPopover :visible="!!filterAnchor" :anchor="filterAnchor" aria-label="流程筛选" @close="closeFilter()">
      <PerformanceFilterField v-model="draft.trigger" :field="{ type: 'select', key: 'trigger', label: '触发方式', options: triggers }" />
      <PerformanceFilterField v-model="draft.status" :field="{ type: 'select', key: 'status', label: '流程状态', options: statusOptions }" />
      <template #footer>
        <PerformanceFilterActions @confirm="closeFilter(true)" @cancel="closeFilter()" @clear="clear" />
      </template>
    </PerformanceFilterPopover>
    <UiTable :columns="columns" :rows="rows" row-key="id" :loading="loading" :max-height="600" aria-label="流程编排列表">
      <template #cell="{ column, row, value }">
        <span v-if="column.key === 'pipeline_name'" :title="value">{{ value }}</span>
        <template v-else-if="column.key === 'plans'">
          <div v-for="plan in row.plans" :key="plan.trigger_code" class="tagged-value">
            {{ plan.trigger_type === 'SCHEDULE' ? plan.schedule_config?.cron || '未设置时间' : triggerLabel(plan.trigger_type) }}
            <UiTag :variant="plan.is_active ? 'success' : 'neutral'" size="small">{{ plan.is_active ? '已启用' : '已停用' }}</UiTag>
          </div>
          <span v-if="!row.plans.length">{{ !canView('ucp.events') ? '无查看权限' : row.trigger_type && row.kinds[0] !== 'SCHEDULED' ? triggerLabel(row.trigger_type) : '未配置计划' }}</span>
        </template>
        <template v-else-if="column.key === 'started_at'">
          <div v-if="row.run" class="tagged-value" title="流程开始时间，不代表数据入库时间">
            {{ formatDateTime(row.run.started_at) }}
            <UiTag variant="blue" size="small">{{ triggerLabel(row.run.trigger_type) }}</UiTag>
          </div>
          <span v-else>{{ canView('ucp.executions') ? '暂无执行记录' : '无查看权限' }}</span>
        </template>
        <template v-else-if="column.key === 'run'">
          <PermissionButton v-if="row.run" menu="ucp.executions" op="V" variant="link" @click="router.push({ name: 'UcpRunDetail', params: { id: row.run.pipeline_run_id } })">
            <UiTag :variant="runStatus(row.run.status).variant" size="small">{{ runStatus(row.run.status).label }}</UiTag>
          </PermissionButton>
          <span v-else>—</span>
        </template>
        <template v-else-if="column.key === 'updated_at'">{{ formatDateTime(value) }}</template>
        <div v-else-if="column.key === 'actions'" class="row-actions">
          <PermissionButton menu="ucp.pipelines" op="V" variant="link" @click="openDesigner(row.pipeline_code)">编排</PermissionButton>
          <PermissionButton menu="ucp.pipelines" op="U" variant="link" :loading="runningId === row.id" @click="runPipeline(row)">执行</PermissionButton>
          <PermissionButton v-if="!row.template" menu="ucp.pipelines" op="U" variant="link" @click="toggleStatus(row)">{{ row.status === 1 ? '禁用' : '启用' }}</PermissionButton>
          <PermissionButton menu="ucp.pipelines" op="D" type="danger" link @click="deletePipeline(row)">删除</PermissionButton>
        </div>
      </template>
    </UiTable>
    <UiPagination :page="page" :page-size="pageSize" :total="filtered.length" :sizes="[20, 50, 100]" @page-change="page = $event" @page-size-change="pageSize = $event" />
  </PerformanceListPage>
</template>

<style scoped>
.pipeline-list {
  box-sizing: border-box;
  height: auto;
  min-height: 100%;
  padding: var(--ui-page-padding);
}
.pipeline-list :deep(.list-page-heading) {
  height: auto;
  margin-bottom: var(--performance-page-title-gap);
}
.pipeline-list :deep(.list-page-title) {
  font-size: var(--ui-page-title-size);
  font-weight: var(--ui-page-title-weight);
  line-height: var(--ui-page-title-line-height);
  color: var(--ui-page-title-color);
}
.pipeline-list :deep(.list-page-content) {
  padding: var(--ui-surface-padding-block) var(--ui-surface-padding);
}
.tagged-value, .row-actions { display: flex; align-items: center; gap: var(--spacing-2); }
.row-actions { gap: var(--spacing-3); }
.tagged-value + .tagged-value { margin-top: var(--spacing-1); }
</style>
