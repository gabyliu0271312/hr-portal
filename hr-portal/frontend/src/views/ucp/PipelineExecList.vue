<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ucpApi, type PipelineExecutionItem, type PartialSeverity } from '@/api/ucp'
import { formatDateOnly, formatDateTime } from '@/utils/datetime'
import PermissionButton from '@/components/PermissionButton.vue'
import PipelineStats from '@/components/ucp/PipelineStats.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiListToolbar from '@/components/ui/UiListToolbar.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import UiTable, { type UiTableColumn } from '@/components/ui/UiTable.vue'
import UiTag from '@/components/ui/UiTag.vue'
import { runStatus, statuses, triggerLabel, triggers } from './pipelineDisplay'
import ManualTriggerDialog from './ManualTriggerDialog.vue'

const MENU_CODE = 'ucp.executions'
const router = useRouter()
const total = ref(0)
const list = ref<PipelineExecutionItem[]>([])
const pipelineCodes = ref<string[]>([])
const loading = ref(false)
const triggerDialogVisible = ref(false)
const filterPipeline = ref('')
const filterStatus = ref('')
const filterTrigger = ref('')
const columns: UiTableColumn[] = [
  { key: 'pipeline_code', label: '流水线编码', minWidth: 190, fill: true },
  { key: 'trace_id', label: 'Trace ID', minWidth: 140 },
  { key: 'status', label: '状态', width: 150 },
  { key: 'steps', label: '步骤', width: 120 },
  { key: 'started_at', label: '开始时间', width: 190 },
  { key: 'duration_ms', label: '耗时', width: 100 },
  { key: 'trigger_type', label: '触发方式', width: 120 },
  { key: 'actions', label: '操作', width: 180, fixed: 'right' },
]
const stats = computed(() => {
  const today = formatDateOnly(new Date())
  return {
    今日运行: list.value.filter(x => formatDateOnly(x.started_at) === today).length,
    运行中: list.value.filter(x => x.status === 'RUNNING').length,
    失败运行: list.value.filter(x => x.status === 'FAILED').length,
    待重试项: list.value.filter(x => x.status === 'FAILED' || x.status === 'PARTIAL_SUCCESS').length,
  }
})

function severityLabel(info: PartialSeverity) {
  const label = { CRITICAL: '严重', WARNING: '警告', NONE: '正常' }[info.severity] || info.severity
  return `${label} · ${info.total_failed}/${info.total}`
}

function formatDuration(ms: number | null) {
  if (ms === null) return '—'
  if (ms < 1000) return `${ms}ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`
  return `${Math.floor(ms / 60_000)}m ${Math.round((ms % 60_000) / 1000)}s`
}

let requestId = 0
async function load() {
  const id = ++requestId
  loading.value = true
  try {
    const res = await ucpApi.executions({
      limit: 100, pipeline_code: filterPipeline.value || undefined,
      status: filterStatus.value || undefined, trigger_type: filterTrigger.value || undefined,
    })
    if (id !== requestId) return
    total.value = res.total
    list.value = res.items
  } catch (e: any) {
    if (id === requestId) ElMessage.error(e?.response?.data?.detail || '加载执行列表失败')
  } finally {
    if (id === requestId) loading.value = false
  }
}

async function refresh() {
  await Promise.all([load(), ucpApi.executionSummaries().then(items => {
    pipelineCodes.value = items.map(item => item.pipeline_code)
  }).catch(() => ElMessage.error('加载流水线选项失败'))])
}

function viewDetail(row: PipelineExecutionItem) {
  router.push({ name: 'UcpRunDetail', params: { id: row.pipeline_run_id } })
}

async function onTriggerDialogSubmit(
  params: { dry_run: boolean; time_range: { start: string; end: string } | null; override_params: Record<string, any> | null },
  resolve: (result: any) => void,
  reject: (err: any) => void
) {
  try {
    const result = await ucpApi.runPipeline('offer_sync', params)
    await refresh()
    resolve(result)
  } catch (e) {
    reject(e)
  }
}

async function seedOfferSync() {
  try {
    await ElMessageBox.confirm(
      '将初始化 Offer 同步 Pipeline 配置（创建凭据、系统、Pipeline、调度任务），确认继续？此操作幂等，已有配置不会被覆盖。',
      '初始化 Offer 同步配置',
      { type: 'info', confirmButtonText: '确认初始化', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  loading.value = true
  try {
    const result = await ucpApi.seedOfferSync()
    ElMessage.success(`初始化完成：凭据 ${result.created.credentials} 个、系统 ${result.created.resources} 个、Pipeline ${result.created.pipelines} 个、调度 Job #${result.created.scheduler_job_id}`)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '初始化失败')
  } finally {
    loading.value = false
  }
}

watch([filterPipeline, filterStatus, filterTrigger], load)
onMounted(refresh)
</script>

<template>
  <UiSurface>
    <strong>流水线执行历史（共 {{ total }} 条）</strong>
    <span v-if="total > list.length" class="muted">以下统计和列表仅展示筛选后的最近 {{ list.length }} 条</span>
    <PipelineStats :stats="stats" />
    <UiListToolbar keyword="" :show-search="false" wrap>
      <template #left>
        <el-select v-model="filterPipeline" class="pipeline" placeholder="全部流水线" aria-label="流水线" clearable filterable>
          <el-option v-for="code in pipelineCodes" :key="code" :label="code" :value="code" />
        </el-select>
        <el-select v-model="filterStatus" placeholder="全部状态" aria-label="状态" clearable>
          <el-option v-for="s in statuses" :key="s.value" :label="s.label" :value="s.value" />
        </el-select>
        <el-select v-model="filterTrigger" placeholder="全部触发方式" aria-label="触发方式" clearable>
          <el-option v-for="t in triggers" :key="t.value" :label="t.label" :value="t.value" />
        </el-select>
      </template>
      <template #actions>
        <PermissionButton :menu="MENU_CODE" op="C" type="primary" @click="triggerDialogVisible = true">手动触发 Offer 同步</PermissionButton>
        <PermissionButton :menu="MENU_CODE" op="C" plain @click="seedOfferSync">初始化配置</PermissionButton>
        <UiButton :loading="loading" @click="refresh">刷新</UiButton>
      </template>
    </UiListToolbar>
    <UiTable :rows="list" :columns="columns" :loading="loading" row-key="pipeline_run_id" empty-text="暂无匹配的执行记录" aria-label="流水线执行历史">
      <template #cell="{ row, column, value }">
        <strong v-if="column.key === 'pipeline_code'" :title="value">{{ value }}</strong>
        <span v-else-if="column.key === 'trace_id'" class="muted" :title="value">{{ value }}</span>
        <template v-else-if="column.key === 'status'">
          <UiTag :variant="runStatus(value).variant" size="small">{{ runStatus(value).label }}</UiTag>
          <div v-if="value === 'PARTIAL_SUCCESS' && row.context_summary?.partial_severity">
            <UiTag :variant="row.context_summary.partial_severity.severity === 'CRITICAL' ? 'danger' : 'yellow'" size="small">{{ severityLabel(row.context_summary.partial_severity) }}</UiTag>
          </div>
        </template>
        <template v-else-if="column.key === 'steps'">
          {{ row.success_steps }}/{{ row.total_steps }}
          <span v-if="row.failed_steps" class="failed">({{ row.failed_steps }} 失败)</span>
        </template>
        <template v-else-if="column.key === 'started_at'">{{ formatDateTime(value) }}</template>
        <template v-else-if="column.key === 'duration_ms'">{{ formatDuration(value) }}</template>
        <template v-else-if="column.key === 'trigger_type'">{{ triggerLabel(value) }}</template>
        <template v-else-if="column.key === 'actions'">
          <PermissionButton :menu="MENU_CODE" op="V" variant="link" @click="viewDetail(row)">查看详情</PermissionButton>
          <PermissionButton v-if="['PARTIAL_SUCCESS', 'FAILED'].includes(row.status)" :menu="MENU_CODE" op="U" variant="link" @click="viewDetail(row)">失败项</PermissionButton>
        </template>
      </template>
    </UiTable>
    <ManualTriggerDialog v-model="triggerDialogVisible" pipeline-code="offer_sync" @submit="onTriggerDialogSubmit" />
  </UiSurface>
</template>

<style scoped>
.el-select { width: calc(var(--spacing-4) * 9); }
.pipeline { width: var(--search-input-width); }
.muted { color: var(--color-text-secondary); font-size: var(--font-size-sm); }
.failed { color: var(--color-danger); }
</style>
