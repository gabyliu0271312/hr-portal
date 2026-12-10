<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { performanceCycleApi, type AggregateDimensionCollection, type AggregateDimensionSettings } from '@/api/performance'
import UiButton from '@/components/ui/UiButton.vue'
import UiFullScreenModal from '@/components/ui/UiFullScreenModal.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import UiTable from '@/components/ui/UiTable.vue'
import UiTag from '@/components/ui/UiTag.vue'
import AggregateDimensionEditor from './AggregateDimensionEditor.vue'
import { dimensionLabels, errorMessage } from './aggregateDimensions'

const props = defineProps<{ cycleId: number }>()
const emit = defineEmits<{ close: [] }>()
const columns = [
  { key: 'kind', label: '维度', width: 340 },
  { key: 'enabled', label: '启用状态', width: 340 },
  { key: 'cards', label: '聚合维度', minWidth: 140, fill: true },
  { key: 'action', label: '操作', width: 100 },
]
const result = ref<AggregateDimensionCollection>()
const selected = ref<AggregateDimensionSettings>()
const loading = ref(false)
const error = ref('')
let request = 0
const settings = computed(() => result.value?.settings ?? [])
const fullscreen = ref<InstanceType<typeof UiFullScreenModal>>()
const previousFocus = document.activeElement as HTMLElement | null

onMounted(() => fullscreen.value?.$el.focus())
onBeforeUnmount(() => previousFocus?.focus())

function trapFocus(event: KeyboardEvent) {
  if (event.key !== 'Tab') return
  const panel = event.currentTarget as HTMLElement
  const controls = [...panel.querySelectorAll<HTMLElement>('button:not(:disabled)')]
  const first = controls[0], last = controls[controls.length - 1]
  if (event.shiftKey ? document.activeElement === first || document.activeElement === panel : document.activeElement === last) {
    event.preventDefault()
    ;(event.shiftKey ? last : first)?.focus()
  }
}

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
  <Teleport to="body">
    <UiFullScreenModal
      ref="fullscreen"
      class="aggregate-dimension-list"
      title="自定义聚合维度"
      role="dialog"
      aria-modal="true"
      aria-label="自定义聚合维度"
      tabindex="-1"
      :inert="Boolean(selected)"
      :show-footer="false"
      content-scroll="inner"
      @back="emit('close')"
      @keydown.esc.stop.prevent="emit('close')"
      @keydown="trapFocus"
    >
      <template #subtitle>可对已有维度进行编辑，自定义聚合维度。在报表统计、校准执行范围中可选择使用「维度」或「聚合维度」进行查看或设置结果分布要求。</template>
      <div class="aggregate-list-page">
        <UiSurface class="aggregate-list-surface" radius="all" min-width="0" padding="var(--performance-aggregate-surface-padding)">
          <div v-if="error" class="aggregate-list-error" role="alert">
            {{ error }} <UiButton variant="link" @click="load">重试</UiButton>
          </div>
          <UiTable v-else class="aggregate-list-table" aria-label="自定义聚合维度" :columns="columns" :rows="settings" row-key="kind" :loading="loading">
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
        </UiSurface>
      </div>
    </UiFullScreenModal>
  </Teleport>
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
:global(html:has(.aggregate-dimension-list)) { overflow: hidden; scrollbar-gutter: auto; }
.aggregate-dimension-list { --ui-fullscreen-background: var(--ui-page-background); outline: none; }
.aggregate-dimension-list :deep(.full-screen-modal-header) { padding-inline: var(--spacing-5); }
.aggregate-dimension-list :deep(.full-screen-modal-header-left) {
  display: grid;
  grid-template-columns: auto auto minmax(0, 1fr);
  grid-template-rows: var(--performance-header-title-line-height) var(--performance-dialog-header-desc-line-height);
  flex: 1;
  height: auto;
}
.aggregate-dimension-list :deep(.full-screen-modal-header-back),
.aggregate-dimension-list :deep(.full-screen-modal-header-gap) { grid-row: 1 / span 2; }
.aggregate-dimension-list :deep(.full-screen-modal-header-title) { grid-column: 3; grid-row: 1; }
.aggregate-dimension-list :deep(.full-screen-modal-header-subtitle) {
  display: block;
  grid-column: 3;
  grid-row: 2;
  overflow: hidden;
  margin: 0;
  color: var(--color-text-secondary);
  font-size: var(--font-size-md);
  line-height: var(--performance-dialog-header-desc-line-height);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.aggregate-dimension-list :deep(.full-screen-modal-header-right) { display: none; }
.aggregate-list-page { display: flex; flex: 1; min-width: 0; padding: var(--spacing-5); }
.aggregate-list-surface { width: 100%; overflow: auto; }
.aggregate-list-table {
  --ui-table-header-height: var(--performance-aggregate-table-row-height);
  --ui-table-row-height: var(--performance-aggregate-table-row-height);
  --ui-table-header-background: var(--color-bg-card);
  outline: var(--ui-control-border-width) solid var(--ui-table-border-color);
  outline-offset: calc(-1 * var(--ui-control-border-width));
}
.aggregate-list-tags, .aggregate-status { display: flex; flex-wrap: wrap; align-items: center; gap: var(--spacing-2); }
.aggregate-status::before { content: ''; flex: none; width: var(--performance-role-status-dot-size); height: var(--performance-role-status-dot-size); border-radius: var(--radius-pill); background: var(--color-text-tertiary); }
.aggregate-status.is-enabled::before { background: var(--performance-role-status-active-dot); }
.aggregate-list-error { color: var(--performance-field-error-color); }
</style>
