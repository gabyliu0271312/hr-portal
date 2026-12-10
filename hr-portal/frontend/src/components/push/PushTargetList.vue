<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, MoreFilled, VideoPlay, Search } from '@element-plus/icons-vue'
import { formatDateTime } from '@/utils/datetime'
import PermissionButton from '@/components/PermissionButton.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDialogShell from '@/components/ui/UiDialogShell.vue'
import UiDrawerShell from '@/components/ui/UiDrawerShell.vue'
import UiTable, { type UiTableColumn } from '@/components/ui/UiTable.vue'
import UiTag from '@/components/ui/UiTag.vue'
import { useUserStore } from '@/stores/user'
import PushTargetDialog from './PushTargetDialog.vue'
import PushRunHistory from './PushRunHistory.vue'
import type { PushTargetOut, SchemaOrphan } from '@/api/push_targets'
import { pushTargetsApi } from '@/api/push_targets'

const props = withDefaults(defineProps<{
  sourceTable: string
  sourceColumns?: any[]
  compact?: boolean
  hideHeader?: boolean
  hideHistory?: boolean
  permissionMenu?: string
}>(), {
  compact: false,
  hideHeader: false,
  permissionMenu: 'warehouse.service',
})

const emit = defineEmits<{ 'targets-change': [targets: PushTargetOut[]] }>()

const targets = ref<PushTargetOut[]>([])
const loading = ref(false)
const running = ref<number | null>(null)
const historyTarget = ref<PushTargetOut | null>(null)
const dialogRef = ref<InstanceType<typeof PushTargetDialog> | null>(null)
const orphanDialogVisible = ref(false)
const orphanLoading = ref(false)
const orphans = ref<SchemaOrphan[]>([])
const activeTargets = computed(() => targets.value.filter((item) => item.is_active).length)
const tableMaxHeight = computed(() => (props.compact ? 300 : 400))
const userStore = useUserStore()
const canDelete = computed(() => userStore.hasOp(props.permissionMenu, 'D'))

async function load() {
  loading.value = true
  try {
    targets.value = await pushTargetsApi.list(props.sourceTable || undefined)
    emit('targets-change', targets.value)
  } catch {
    ElMessage.error('加载推送配置失败')
  } finally {
    loading.value = false
  }
}

async function runNow(target: PushTargetOut) {
  running.value = target.id
  try {
    const res = await pushTargetsApi.run(target.id)
    ElMessage.success(res.message || '推送成功')
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '推送失败')
  } finally {
    running.value = null
  }
}

async function remove(target: PushTargetOut) {
  const confirmed = await ElMessageBox.confirm(`确认删除推送配置「${target.name}」？`, '确认删除', {
    type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消',
  }).catch(() => false)
  if (!confirmed) return
  try {
    await pushTargetsApi.remove(target.id)
    ElMessage.success('已删除')
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '删除失败')
  }
}

function handleRowAction(action: string, target: PushTargetOut) {
  if (action === 'history' && !props.hideHistory) historyTarget.value = target
  if (action === 'delete' && canDelete.value) void remove(target)
}

async function checkOrphans() {
  orphanLoading.value = true
  orphanDialogVisible.value = true
  try {
    orphans.value = await pushTargetsApi.schemaOrphans()
  } catch {
    ElMessage.error('检查孤儿 Schema 失败')
  } finally {
    orphanLoading.value = false
  }
}

const pushColumns: UiTableColumn[] = [
  { key: 'name', label: '名称', minWidth: 140 },
  { key: 'push_type', label: '推送方式', width: 120 },
  { key: 'is_active', label: '状态', width: 80 },
  { key: 'last_push_at', label: '最近推送', minWidth: 160 },
  { key: 'actions', label: '操作', width: 240, fixed: 'right' },
]
const orphanColumns: UiTableColumn[] = [
  { key: 'schema', label: 'Schema', minWidth: 300 },
  { key: 'object_count', label: '对象数', width: 100 },
  { key: 'safe_to_delete', label: '状态', minWidth: 180 },
  { key: 'reason', label: '说明', minWidth: 180 },
]

const PUSH_TYPE_LABELS: Record<string, string> = {
  external_db: '写入数据库',
  http_push: 'HTTP 推送',
  api_expose: 'API 暴露',
  db_realtime: '实时数据库',
  db_snapshot: '快照数据库',
  feishu_sheet: '飞书表格',
}

watch(() => props.sourceTable, () => load())
onMounted(load)
</script>

<template>
  <div class="push-target-list" :class="{ 'is-compact': compact }">
    <div v-if="!hideHeader" class="push-list-header">
      <PermissionButton :menu="permissionMenu" op="D" plain @click="checkOrphans">
        <el-icon style="margin-right: 4px"><Search /></el-icon>检查孤儿 Schema
      </PermissionButton>
      <PermissionButton :menu="permissionMenu" op="C" type="primary" @click="dialogRef?.open()">
        <el-icon style="margin-right: 4px"><Plus /></el-icon>新增推送
      </PermissionButton>
    </div>
    <div v-else class="push-list-toolbar">
      <span class="push-summary">已配置 {{ targets.length }} 个推送配置，启用 {{ activeTargets }} 个</span>
      <PermissionButton :menu="permissionMenu" op="D" plain @click="checkOrphans">
        <el-icon style="margin-right: 4px"><Search /></el-icon>检查孤儿 Schema
      </PermissionButton>
      <PermissionButton :menu="permissionMenu" op="C" type="primary" plain @click="dialogRef?.open()">
        <el-icon style="margin-right: 4px"><Plus /></el-icon>新增推送
      </PermissionButton>
    </div>

    <el-empty v-if="!loading && !targets.length" :image-size="compact ? 72 : 120" description="暂无推送配置" />

    <UiTable
      v-else :columns="pushColumns" :rows="targets" :loading="loading" :max-height="tableMaxHeight"
      aria-label="推送配置"
    >
      <template #cell="{ row, column, value }">
        <UiTag v-if="column.key === 'push_type'" size="small">
          {{ PUSH_TYPE_LABELS[row.push_type] ?? row.push_type }}
        </UiTag>
        <UiTag v-else-if="column.key === 'is_active'" size="small" :variant="row.is_active ? 'success' : 'neutral'">
          {{ row.is_active ? '启用' : '禁用' }}
        </UiTag>
        <template v-else-if="column.key === 'last_push_at'">
          <template v-if="row.last_push_at">
            <UiTag size="small" :variant="row.last_status === 'success' ? 'success' : 'danger'">
              {{ row.last_status === 'success' ? '成功' : '失败' }}
            </UiTag>
            <span class="push-last-detail">{{ formatDateTime(row.last_push_at) }} · {{ row.last_rows }} 行</span>
          </template>
          <span v-else style="color: var(--color-text-placeholder)">—</span>
        </template>
        <div v-else-if="column.key === 'actions'" class="push-row-actions">
          <PermissionButton v-if="row.push_type !== 'api_expose'" :menu="permissionMenu" op="C" size="small" type="primary" link
            :loading="running === row.id" @click="runNow(row)">
            <el-icon><VideoPlay /></el-icon>{{ row.push_type === 'db_realtime' ? '推送' : row.push_type === 'db_snapshot' ? '立即同步' : '立即推送' }}
          </PermissionButton>
          <PermissionButton :menu="permissionMenu" op="U" size="small" type="primary" link @click="dialogRef?.open(row)">
            编辑
          </PermissionButton>
          <el-dropdown v-if="!props.hideHistory || canDelete" trigger="click" @command="(action: string) => handleRowAction(action, row)">
            <UiButton variant="link" aria-label="更多操作"><el-icon><MoreFilled /></el-icon></UiButton>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item v-if="!props.hideHistory" command="history">历史</el-dropdown-item>
                <el-dropdown-item v-if="canDelete" command="delete" :divided="!props.hideHistory" class="push-delete-action">删除</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
        <template v-else>{{ value }}</template>
      </template>
    </UiTable>

    <UiDialogShell v-model="orphanDialogVisible" title="孤儿 Schema 检查" width="var(--performance-dialog-md-width)">
      <UiTable v-if="orphanLoading || orphans.length" :columns="orphanColumns" :rows="orphans" row-key="schema" :loading="orphanLoading">
        <template #cell="{ row, column, value }">
          <UiTag v-if="column.key === 'safe_to_delete'" :variant="row.safe_to_delete ? 'yellow' : 'success'">
            {{ row.safe_to_delete ? '未被引用' : '仍被引用' }}
          </UiTag>
          <template v-else>{{ value }}</template>
        </template>
      </UiTable>
      <el-empty v-else description="未发现孤儿 Schema" />
    </UiDialogShell>

    <UiDrawerShell
      :model-value="!!historyTarget"
      :title="`推送历史 · ${historyTarget?.name}`"
      @close="historyTarget = null"
    >
      <PushRunHistory v-if="historyTarget" :push-target-id="historyTarget.id" class="push-history" />
    </UiDrawerShell>

    <PushTargetDialog
      ref="dialogRef"
      :source-table="sourceTable"
      :source-columns="sourceColumns"
      @done="load"
    />
  </div>
</template>


<style scoped>
.push-target-list { display: grid; gap: var(--spacing-3); min-width: 0; }
.push-list-header, .push-list-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: var(--spacing-3); }
.push-summary, .push-last-detail { color: var(--color-text-secondary); font-size: var(--font-size-xs); }
.push-last-detail { margin-left: var(--spacing-2); }
.push-history { flex: 1; min-width: 0; overflow: auto; padding: var(--spacing-4); }
.push-row-actions { display: flex; align-items: center; gap: var(--spacing-3); }
.push-row-actions :deep(.el-button + .el-button) { margin-left: 0; }
.push-delete-action { color: var(--color-text-danger-strong); }
.is-compact :deep(.el-empty) { padding: var(--spacing-4) 0; }
</style>
