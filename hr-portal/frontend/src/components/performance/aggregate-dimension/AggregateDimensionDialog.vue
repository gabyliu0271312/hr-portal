<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { performanceCycleApi, type AggregateDimensionCollection, type AggregateDimensionSettings } from '@/api/performance'
import UiButton from '@/components/ui/UiButton.vue'
import UiTable from '@/components/ui/UiTable.vue'
import UiTag from '@/components/ui/UiTag.vue'
import PerformanceDialogShell from '../PerformanceDialogShell.vue'
import SpaceLeftOutlinedIcon from '../SpaceLeftOutlinedIcon.vue'
import AggregateDimensionEditor from './AggregateDimensionEditor.vue'
import { dimensionLabels, errorMessage } from './aggregateDimensions'

const props = defineProps<{ cycleId: number }>()
const emit = defineEmits<{ close: [] }>()
const columns = [
  { key: 'kind', label: '维度', width: 340 },
  { key: 'enabled', label: '启用状态', width: 340 },
  { key: 'cards', label: '聚合维度', minWidth: 140 },
  { key: 'action', label: '操作', width: 100 },
]
const result = ref<AggregateDimensionCollection>()
const selected = ref<AggregateDimensionSettings>()
const loading = ref(false)
const error = ref('')
let request = 0
const settings = computed(() => result.value?.settings ?? [])

async function load() {
  const id = ++request
  selected.value = undefined
  result.value = undefined
  error.value = ''
  loading.value = true
  try {
    const data = await performanceCycleApi.aggregateDimensions(props.cycleId)
    if (request === id) result.value = data
  } catch (cause) {
    if (request === id) error.value = errorMessage(cause, '聚合维度加载失败')
  } finally {
    if (request === id) loading.value = false
  }
}

function saved(value: AggregateDimensionSettings) {
  if (result.value) result.value.settings = result.value.settings.map(setting => setting.kind === value.kind ? value : setting)
  selected.value = undefined
}

watch(() => props.cycleId, load, { immediate: true })
</script>

<template>
  <PerformanceDialogShell
    :model-value="true"
    title="自定义聚合维度"
    width="var(--performance-aggregate-dialog-width)"
    dialog-class="aggregate-dimension-list"
    :dismissible="!selected"
    @close="emit('close')"
  >
    <template #header="{ titleId }">
      <div class="aggregate-list-header" :inert="Boolean(selected)">
        <UiButton class="aggregate-list-back" variant="text" @click="emit('close')">
          <template #icon><SpaceLeftOutlinedIcon /></template>返回
        </UiButton>
        <div class="aggregate-list-heading">
          <h2 :id="titleId">自定义聚合维度</h2>
          <p>可对已有维度进行编辑，自定义聚合维度。在报表统计、校准执行范围中可选择使用「维度」或「聚合维度」进行查看或设置结果分布要求。</p>
        </div>
      </div>
    </template>
    <div :inert="Boolean(selected)">
      <div v-if="error" class="aggregate-list-error" role="alert">
        {{ error }} <UiButton variant="link" @click="load">重试</UiButton>
      </div>
      <UiTable v-else aria-label="自定义聚合维度" :columns="columns" :rows="settings" row-key="kind" :loading="loading">
        <template #cell="{ row, column }">
          <template v-if="column.key === 'kind'">{{ dimensionLabels[row.kind as keyof typeof dimensionLabels] }}</template>
          <span v-else-if="column.key === 'enabled'" class="aggregate-status" :class="{ 'is-enabled': row.enabled }">{{ row.enabled ? '已启用' : '未启用' }}</span>
          <div v-else-if="column.key === 'cards'" class="aggregate-list-tags">
            <template v-if="row.enabled && row.cards.length">
              <UiTag v-for="card in row.cards" :key="card.id" :title="card.names['zh-CN']">{{ card.names['zh-CN'] }}</UiTag>
            </template>
            <template v-else>--</template>
          </div>
          <UiButton v-else variant="link" @click="selected = row">编辑</UiButton>
        </template>
      </UiTable>
    </div>
  </PerformanceDialogShell>
  <AggregateDimensionEditor
    v-if="selected && result"
    :key="`${cycleId}-${selected.kind}`"
    :cycle-id="cycleId"
    :setting="selected"
    :options="result.options"
    @close="selected = undefined"
    @reload="load"
    @saved="saved"
  />
</template>

<style scoped>
.aggregate-list-header { display: flex; align-items: flex-start; gap: var(--spacing-4); padding: var(--spacing-6); }
.aggregate-list-back { color: var(--color-text-primary); }
.aggregate-list-heading { min-width: 0; border-inline-start: var(--ui-control-border-width) solid var(--color-line-divider); padding-inline-start: var(--spacing-4); }
.aggregate-list-heading h2 { margin: 0; font: var(--font-weight-semibold) var(--ui-dialog-title-size)/var(--ui-dialog-title-line-height) var(--font-sans); }
.aggregate-list-heading p { margin: var(--performance-dialog-header-desc-gap) 0 0; color: var(--color-text-secondary); }
.aggregate-list-tags, .aggregate-status { display: flex; flex-wrap: wrap; align-items: center; gap: var(--spacing-2); }
.aggregate-status::before { content: ''; flex: none; width: var(--performance-role-status-dot-size); height: var(--performance-role-status-dot-size); border-radius: var(--radius-pill); background: var(--color-text-tertiary); }
.aggregate-status.is-enabled::before { background: var(--performance-role-status-active-dot); }
.aggregate-list-error { color: var(--performance-field-error-color); }
:global(.aggregate-dimension-list .performance-dialog__footer) { display: none; }
</style>
