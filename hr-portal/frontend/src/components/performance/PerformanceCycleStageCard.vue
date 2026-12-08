<template>
  <UiSurface class="stage-card" radius="all" min-width="0" padding="var(--spacing-4)">
    <header class="stage-card__head">
      <UiButton v-if="sortable" variant="text" class="stage-card__handle" data-drag-handle :disabled="disabled" :aria-label="`调整${stage.name || '未命名环节'}的顺序`" title="按空格或回车开始排序，使用方向键移动">
        <template #icon><svg viewBox="0 0 16 16" width="1em" height="1em"><path d="M5 3h2v2H5zm4 0h2v2H9zM5 7h2v2H5zm4 0h2v2H9zM5 11h2v2H5zm4 0h2v2H9z" fill="currentColor" /></svg></template>
      </UiButton>
      <UiButton variant="text" class="stage-card__toggle" data-stage-toggle :aria-expanded="expanded" :aria-controls="detailsId" @click="emit('toggle')">
        <strong>{{ stage.name || '未命名环节' }}</strong><component :is="expanded ? ArrowUp : ArrowDown" aria-hidden="true" />
      </UiButton>
    </header>
    <p v-if="executor" class="stage-card__executor">执行人：{{ executor }}</p>
    <div v-show="expanded" :id="detailsId" class="stage-card__details">
      <template v-if="editable">
        <label :for="`${detailsId}-name`">环节名称</label>
        <input :id="`${detailsId}-name`" class="stage-card__name" :value="stage.name" type="text" autocomplete="off" :disabled="disabled" :aria-invalid="!stage.name.trim() || undefined" :aria-describedby="!stage.name.trim() ? `${detailsId}-error` : undefined" @input="emit('rename', ($event.target as HTMLInputElement).value)" @keydown.enter.prevent />
        <small v-if="!stage.name.trim()" :id="`${detailsId}-error`" class="stage-card__error">请输入环节名称</small>
      </template>
      <div>包含的模板环节</div>
      <UiTable class="stage-card__sources" aria-label="包含的模板环节" :columns="editable ? columns : columns.slice(0, 2)" :rows="rows" row-key="key">
        <template #cell="{ row, column, value }">
          <UiButton v-if="column.key === 'action'" variant="link" aria-haspopup="dialog" :aria-expanded="active?.row.key === row.key" :aria-label="`调整环节：${row.template_name} · ${row.name}`" :disabled="disabled || (!row.canSplit && !row.targets.length)" @click="openAdjust($event, row)">调整环节</UiButton>
          <span v-else :title="value">{{ value }}</span>
        </template>
      </UiTable>
    </div>
    <PerformancePopover :visible="Boolean(active)" :anchor="active?.anchor ?? null" role="dialog" aria-label="调整环节" width="auto" align="end" :show-arrow="false" close-on-outside @close="closeAdjust()">
      <div v-if="active" ref="adjustPanel" class="stage-card__adjust" @keydown.esc.stop.prevent="closeAdjust(true)">
        <UiButton v-if="active.row.canSplit" variant="text" @click="move()">设为新环节</UiButton>
        <span v-if="active.row.targets.length" class="stage-card__executor">移动到周期环节</span>
        <UiButton v-for="target in active.row.targets" :key="target.id" variant="text" @click="move(target.id)">{{ target.name || '未命名环节' }}</UiButton>
      </div>
    </PerformancePopover>
  </UiSurface>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from 'vue'
import { ArrowDown, ArrowUp } from '@element-plus/icons-vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import UiTable from '@/components/ui/UiTable.vue'
import PerformancePopover from './PerformancePopover.vue'
import type { PerformanceCycleStage, PerformanceCycleStageOptions } from '@/api/performance'

type Member = PerformanceCycleStage['members'][number]
type Node = PerformanceCycleStageOptions['nodes'][number]
interface SourceRow extends Pick<Node, 'name' | 'template_name'> {
  key: string
  member: Member
  canSplit: boolean
  targets: PerformanceCycleStage[]
}
const props = defineProps<{
  stage: PerformanceCycleStage
  nodes: Map<string, Node>
  templates: Map<number, string>
  targets: (stage: PerformanceCycleStage, member: Member) => PerformanceCycleStage[]
  expanded: boolean
  editable: boolean
  sortable: boolean
  disabled: boolean
}>()
const emit = defineEmits<{ toggle: []; rename: [name: string]; move: [member: Member, targetId?: string] }>()
const detailsId = useId()
const columns = [{ key: 'name', label: '环节名称', minWidth: 112 }, { key: 'template_name', label: '所属模板', minWidth: 112 }, { key: 'action', label: '操作', width: 88 }]
const active = ref<{ row: SourceRow; anchor: HTMLElement } | null>(null)
const adjustPanel = ref<HTMLElement>()
const keyOf = (member: Member) => `${member.template_id}:${member.node_id}`
const executor = computed(() => [...new Set(props.stage.members.map(member => props.nodes.get(keyOf(member))?.executor_label).filter(Boolean))].join('、'))
const rows = computed<SourceRow[]>(() => props.stage.members.map(member => {
  const key = keyOf(member)
  const node = props.nodes.get(key)
  return { key, member, name: node?.name || member.node_id, template_name: node?.template_name || props.templates.get(member.template_id) || String(member.template_id), canSplit: Boolean(node && props.stage.members.length > 1), targets: props.editable ? props.targets(props.stage, member) : [] }
}))
async function openAdjust(event: MouseEvent, row: SourceRow) {
  if (active.value?.row.key === row.key) { closeAdjust(true); return }
  active.value = { row, anchor: event.currentTarget as HTMLElement }
  await nextTick()
  await nextTick()
  adjustPanel.value?.querySelector<HTMLButtonElement>('button')?.focus()
}
function closeAdjust(restoreFocus = false) {
  const anchor = active.value?.anchor
  active.value = null
  if (restoreFocus) anchor?.focus()
}
function move(targetId?: string) {
  const member = active.value?.row.member
  if (!member || props.disabled || !props.editable) return
  closeAdjust()
  emit('move', member, targetId)
}
watch(() => [props.stage, props.expanded, props.editable, props.disabled], () => closeAdjust())
</script>

<style scoped>
.stage-card { margin-bottom: var(--spacing-2); border: var(--ui-control-border-width) solid var(--color-line-divider); }
.stage-card__head { display: flex; align-items: center; gap: var(--spacing-2); }
.stage-card__handle { height: var(--performance-icon-button-size); color: var(--color-text-secondary); cursor: grab; touch-action: none; }
.stage-card__handle:active { cursor: grabbing; }
.stage-card__toggle { flex: 1; height: auto; min-height: var(--performance-icon-button-size); padding: 0; color: var(--color-text-primary); text-align: start; white-space: normal; }
.stage-card__toggle :deep(.performance-button__content) { width: 100%; justify-content: space-between; gap: var(--spacing-2); overflow-wrap: anywhere; }
.stage-card__toggle svg { flex: none; width: var(--performance-info-icon-size); height: var(--performance-info-icon-size); }
.stage-card__executor { margin: var(--spacing-1) 0 0; color: var(--color-text-secondary); }
.stage-card__details { display: grid; min-width: 0; gap: var(--spacing-2); margin-top: var(--spacing-3); color: var(--color-text-secondary); }
.stage-card__name { width: 100%; min-width: 0; height: var(--performance-control-height); box-sizing: border-box; padding-inline: var(--spacing-3); border: var(--ui-control-border-width) solid var(--color-line-control); border-radius: var(--performance-control-radius); background: var(--color-surface-card); color: var(--color-text-primary); font: inherit; }
.stage-card__name:focus { border-color: var(--color-primary); outline: none; }
.stage-card__name[aria-invalid="true"] { border-color: var(--performance-field-error-color); }
.stage-card__error { color: var(--performance-field-error-color); }
.stage-card__sources { --ui-table-row-height: var(--performance-control-height); --ui-table-header-height: var(--performance-control-height); --ui-table-header-background: var(--ui-page-background); --ui-table-row-hover-background: var(--color-surface-disabled); overflow: hidden; border-radius: var(--radius-lg); background: var(--ui-page-background); }
.stage-card__sources :deep(.ui-table__grid) { border-top: 0; }
.stage-card__sources :deep(tbody tr:last-child td) { border-bottom: 0; }
.stage-card__adjust { display: grid; justify-items: stretch; gap: var(--spacing-1); }
.stage-card__adjust .performance-button { justify-content: flex-start; height: auto; min-height: var(--performance-control-height); padding-inline: var(--spacing-2); white-space: normal; text-align: start; }
</style>
