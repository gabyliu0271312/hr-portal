<template>
  <PerformanceDialogShell :model-value="modelValue" title="身份切换消息测试记录" width="var(--performance-identity-records-dialog-width)" @update:model-value="$emit('update:modelValue', $event)">
    <el-alert type="warning" :closable="false" title="原业务接收方始终零投递。默认仅记录；admin 开放受控投递后，每次一条独立汇总，样式验证另发一条样例。" />
    <div class="toolbar"><UiCheckbox v-model="verifyStyle">验证样式（仅 1 条样例）</UiCheckbox><UiButton :loading="loading" @click="load">刷新记录</UiButton></div>
    <UiTable :rows="runs" :columns="columns" :loading="loading" :max-height="500" row-key="id" aria-label="身份切换消息测试记录列表" empty-text="暂无测试记录。切换期间的通知触发后会在这里记录，不会为单纯查看页面伪造通知。">
      <template #cell="{ row, column, value }">
        <template v-if="column.key === 'id'"><div>{{ row.id.slice(0, 8) }}</div><small>{{ row.environment }} · {{ row.target_employee_no }}</small></template>
        <template v-else-if="column.key === 'original_delivery_count'">{{ value }} 条</template>
        <template v-else-if="column.key === 'sample_status'">{{ statusLabel(row.sample_status) }} / {{ statusLabel(row.summary_status) }}</template>
        <template v-else-if="column.key === 'actions'">
          <UiButton variant="link" @click="selected = row">查看明细</UiButton>
          <UiButton v-if="row.can_deliver" variant="link" :disabled="sending" @click="deliver(row)">受控测试投递</UiButton>
        </template>
        <template v-else>{{ value }}</template>
      </template>
    </UiTable>
    <section v-if="selected" class="details"><h3>批次 {{ selected.id }}</h3><p>来源：{{ selected.source }}</p><el-alert v-if="selected.delivery_error" type="warning" :closable="false" :title="selected.delivery_error" /><p>生成成功不等于实际送达。原始通知逐条核验，样例和汇总的投递状态独立记录。</p><article v-for="(item, index) in selected.items" :key="index"><strong>{{ item.title }}</strong><pre>{{ item.content }}</pre><small>原计划接收人数：{{ item.receiver_count }}</small></article></section>
  </PerformanceDialogShell>
</template>
<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import { identitySwitchApi, type NotificationTestRun } from '@/api/identitySwitch'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiCheckbox from '@/components/ui/UiCheckbox.vue'
import UiTable, { type UiTableColumn } from '@/components/ui/UiTable.vue'

const props = defineProps<{ modelValue: boolean }>()
defineEmits<{ 'update:modelValue': [value: boolean] }>()
const columns: UiTableColumn[] = [
  { key: 'id', label: '批次', minWidth: 150 },
  { key: 'planned_count', label: '原计划人数', width: 105 },
  { key: 'error_count', label: '生成异常', width: 95 },
  { key: 'original_delivery_count', label: '原业务投递', width: 105 },
  { key: 'sample_status', label: '样例 / 汇总', minWidth: 165 },
  { key: 'actions', label: '操作', minWidth: 150 },
]
const runs = ref<NotificationTestRun[]>([])
const selected = ref<NotificationTestRun | null>(null)
const verifyStyle = ref(true)
const loading = ref(false)
const sending = ref(false)
function statusLabel(value: string) {
  return ({ recorded: '仅记录', sent: '已发送', sending: '待核对', unknown: '结果未确认', skipped: '已拦截', not_requested: '未请求' } as Record<string, string>)[value] || value
}
async function load() {
  loading.value = true
  try { runs.value = (await identitySwitchApi.runs()).items }
  finally { loading.value = false }
}
async function deliver(row: NotificationTestRun) {
  try { await ElMessageBox.confirm(`仅向 admin 配置且不在原名单内的测试接收人投递${verifyStyle.value ? '一条样例和' : ''}一条汇总。不会向原业务接收方发送。`, '确认受控测试投递', { confirmButtonText: '确认投递', cancelButtonText: '取消' }) }
  catch { return }
  sending.value = true
  try { selected.value = await identitySwitchApi.deliver(row.id, verifyStyle.value); await load() }
  finally { sending.value = false }
}
watch(() => props.modelValue, (visible) => {
  if (visible) void load()
}, { immediate: true })
</script>
<style scoped>
.toolbar { display: flex; gap: var(--spacing-3); justify-content: space-between; margin: var(--spacing-4) 0; flex-wrap: wrap; }
small { color: var(--color-text-secondary); }
.details { margin-top: var(--spacing-5); border-top: var(--ui-control-border-width) solid var(--color-border); padding-top: var(--spacing-3); }
article { padding: var(--spacing-3) 0; border-bottom: var(--ui-control-border-width) solid var(--color-border); }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font-family: inherit; }
</style>
