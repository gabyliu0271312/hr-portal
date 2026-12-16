<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { pipelineTemplateApi, ucpApi } from '@/api/ucp'
import { useUserStore } from '@/stores/user'
import { formatDateTime } from '@/utils/datetime'
import PermissionButton from '@/components/PermissionButton.vue'
import PipelineStats from '@/components/ucp/PipelineStats.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiListToolbar from '@/components/ui/UiListToolbar.vue'
import UiPagination from '@/components/ui/UiPagination.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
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
const filterTrigger = ref('')
const filterStatus = ref<number | string>('')
const runningId = ref<number | null>(null)
const columns: UiTableColumn[] = [
  { key: 'pipeline_name', label: '名称 / 流水线编码', minWidth: 210, fill: true },
  { key: 'plans', label: '调度计划', minWidth: 190 },
  { key: 'started_at', label: '最近执行时间', width: 190 },
  { key: 'run', label: '执行结果', width: 110 },
  { key: 'updated_at', label: '配置更新时间', width: 190 },
  { key: 'status', label: '状态', width: 90 },
  { key: 'id', label: 'ID', width: 70 },
  { key: 'actions', label: '操作', width: 210, fixed: 'right' },
]
const filtered = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return items.value.filter(row => (!filterTrigger.value || row.kinds.includes(filterTrigger.value))
    && (!filterStatus.value || (!row.template && row.status === filterStatus.value))
    && `${row.pipeline_name} ${row.pipeline_code}`.toLowerCase().includes(kw))
})
const rows = computed(() => filtered.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
const stats = computed(() => ({
  流程总数: filtered.value.length,
  启用流程: filtered.value.filter(row => row.status === 1).length,
  禁用流程: filtered.value.filter(row => row.status === 2).length,
  最近失败流程: canView('ucp.executions') ? filtered.value.filter(row => row.run?.status === 'FAILED').length : '—',
}))
watch([keyword, filterTrigger, filterStatus, pageSize], () => { page.value = 1 })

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
  <UiSurface>
    <strong>流程编排</strong>
    <span class="muted">最近执行时间为流程开始时间，不代表数据入库时间。</span>
    <PipelineStats :stats="stats" />
    <UiListToolbar v-model:keyword="keyword" search-placeholder="搜索流水线编码/名称" wrap>
      <template #filters>
        <el-select v-model="filterTrigger" placeholder="触发方式" clearable>
          <el-option v-for="t in triggers" :key="t.value" :label="t.label" :value="t.value" />
        </el-select>
        <el-select v-model="filterStatus" placeholder="状态" clearable>
          <el-option label="启用" :value="1" /><el-option label="禁用" :value="2" />
        </el-select>
      </template>
      <template #actions>
        <UiButton :loading="loading" @click="loadList">刷新</UiButton>
        <PermissionButton menu="ucp.pipelines" op="C" type="primary" @click="openDesigner()">创建流水线</PermissionButton>
      </template>
    </UiListToolbar>
    <UiTable :columns="columns" :rows="rows" row-key="id" :loading="loading" aria-label="流程编排">
      <template #cell="{ column, row, value }">
        <template v-if="column.key === 'pipeline_name'"><strong :title="value">{{ value }}</strong><div class="muted" :title="row.pipeline_code">{{ row.pipeline_code }}</div></template>
        <template v-else-if="column.key === 'plans'">
          <div v-for="plan in row.plans" :key="plan.trigger_code">
            {{ plan.trigger_type === 'SCHEDULE' ? plan.schedule_config?.cron || '未设置时间' : triggerLabel(plan.trigger_type) }}
            <UiTag :variant="plan.is_active ? 'success' : 'neutral'" size="small">{{ plan.is_active ? '已启用' : '已停用' }}</UiTag>
          </div>
          <span v-if="!row.plans.length">{{ !canView('ucp.events') ? '无查看权限' : row.trigger_type && row.kinds[0] !== 'SCHEDULED' ? triggerLabel(row.trigger_type) : '未配置计划' }}</span>
        </template>
        <template v-else-if="column.key === 'started_at'">
          <template v-if="row.run">{{ formatDateTime(row.run.started_at) }}<div class="muted">{{ triggerLabel(row.run.trigger_type) }}</div></template>
          <span v-else>{{ canView('ucp.executions') ? '暂无执行记录' : '无查看权限' }}</span>
        </template>
        <template v-else-if="column.key === 'run'">
          <PermissionButton v-if="row.run" menu="ucp.executions" op="V" variant="link" @click="router.push({ name: 'UcpRunDetail', params: { id: row.run.pipeline_run_id } })">
            <UiTag :variant="runStatus(row.run.status).variant" size="small">{{ runStatus(row.run.status).label }}</UiTag>
          </PermissionButton>
          <span v-else>—</span>
        </template>
        <template v-else-if="column.key === 'updated_at'">{{ formatDateTime(value) }}</template>
        <template v-else-if="column.key === 'status'">{{ row.template ? '已保存' : value === 1 ? '启用' : '禁用' }}</template>
        <template v-else-if="column.key === 'actions'">
          <PermissionButton menu="ucp.pipelines" op="V" variant="link" @click="openDesigner(row.pipeline_code)">编排</PermissionButton>
          <PermissionButton menu="ucp.pipelines" op="U" variant="link" :loading="runningId === row.id" @click="runPipeline(row)">执行</PermissionButton>
          <PermissionButton v-if="!row.template" menu="ucp.pipelines" op="U" variant="link" @click="toggleStatus(row)">{{ row.status === 1 ? '禁用' : '启用' }}</PermissionButton>
          <PermissionButton menu="ucp.pipelines" op="D" type="danger" link @click="deletePipeline(row)">删除</PermissionButton>
        </template>
        <template v-else>{{ value }}</template>
      </template>
    </UiTable>
    <UiPagination :page="page" :page-size="pageSize" :total="filtered.length" :sizes="[20, 50, 100]" @page-change="page = $event" @page-size-change="pageSize = $event" />
  </UiSurface>
</template>

<style scoped>
.muted { color: var(--color-text-secondary); font-size: var(--font-size-sm); }
strong + span { margin-left: var(--spacing-3); }
.el-select { width: calc(var(--spacing-4) * 9); }
</style>
