<template>
  <UiSurface class="stage-card" radius="all" min-width="0" padding="var(--spacing-4)">
    <PerformanceHorizontalDragHandle v-if="sortable" class="stage-card__handle" :label="`调整${stage.name || '未命名环节'}的顺序`" :dragging="dragging" :disabled="disabled" title="按空格或回车开始排序，使用方向键移动" />
    <div v-if="nodeType" class="stage-card__icon" aria-hidden="true"><PerformanceWorkflowStageIcon :type="nodeType" /></div>
    <div class="stage-card__body">
      <header class="stage-card__head">
        <div class="stage-card__heading">
          <strong>{{ stage.name || '未命名环节' }}</strong>
          <div v-if="nodeType || executor" class="stage-card__meta">
            <span v-if="nodeType">{{ performanceWorkflowStageLabel(nodeType) }}</span>
            <span v-if="nodeType && executor" class="stage-card__divider" aria-hidden="true" />
            <span v-if="executor">执行人：{{ executor }}</span>
          </div>
        </div>
        <PerformanceExpandButton class="stage-card__toggle" data-stage-toggle variant="neutral" icon-variant="regular" :expanded="expanded" :label="`${expanded ? '收起' : '展开'}${stage.name || '未命名环节'}`" :aria-controls="detailsId" @toggle="emit('toggle')" />
      </header>
      <div v-show="expanded" :id="detailsId" class="stage-card__details">
        <template v-if="editable">
          <label :for="`${detailsId}-name`">环节名称</label>
          <input :id="`${detailsId}-name`" class="stage-card__name" :value="stage.name" type="text" autocomplete="off" :disabled="disabled" :aria-invalid="!stage.name.trim() || undefined" :aria-describedby="!stage.name.trim() ? `${detailsId}-error` : undefined" @input="emit('rename', ($event.target as HTMLInputElement).value)" @keydown.enter.prevent />
          <small v-if="!stage.name.trim()" :id="`${detailsId}-error`" class="stage-card__error">请输入环节名称</small>
        </template>
        <div>包含的模板环节</div>
        <div ref="sources" class="stage-card__sources">
          <UiTable aria-label="包含的模板环节" :columns="columns" :rows="rows" row-key="key">
            <template #cell="{ row, column, value }">
              <PerformanceCycleStageAdjustMenu v-if="column.key === 'action'" :label="`调整环节：${row.template_name} · ${row.name}`" :can-split="row.canSplit" :targets="row.targets" :disabled="disabled || !expanded || (!row.canSplit && !row.targets.length)" @move="emit('move', row.member, $event)" />
              <span v-else :title="value">{{ value }}</span>
            </template>
          </UiTable>
        </div>
      </div>
    </div>
  </UiSurface>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useId } from 'vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import UiTable from '@/components/ui/UiTable.vue'
import PerformanceWorkflowStageIcon from '@/views/performance/PerformanceWorkflowStageIcon.vue'
import PerformanceCycleStageAdjustMenu from './PerformanceCycleStageAdjustMenu.vue'
import PerformanceExpandButton from './PerformanceExpandButton.vue'
import PerformanceHorizontalDragHandle from './PerformanceHorizontalDragHandle.vue'
import { performanceWorkflowStageLabel } from './performanceExecutorOptions'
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
  dragging: boolean
  disabled: boolean
}>()
const emit = defineEmits<{ toggle: []; rename: [name: string]; move: [member: Member, targetId?: string] }>()
const detailsId = useId()
const sources = ref<HTMLElement>()
const sourcesWidth = ref(0)
const actionWidth = 80
const columns = computed(() => {
  const contentWidth = Math.max(224, sourcesWidth.value - (props.editable ? actionWidth : 0))
  const nameWidth = contentWidth * 7 / 17
  const layout = [{ key: 'name', label: '环节名称', width: nameWidth }, { key: 'template_name', label: '所属模板', width: contentWidth - nameWidth }]
  return props.editable ? [...layout, { key: 'action', label: '操作', width: actionWidth }] : layout
})
let observer: ResizeObserver | undefined
onMounted(() => {
  observer = new ResizeObserver(([entry]) => { sourcesWidth.value = entry.contentRect.width })
  if (sources.value) observer.observe(sources.value)
})
onBeforeUnmount(() => observer?.disconnect())
const keyOf = (member: Member) => `${member.template_id}:${member.node_id}`
const memberNodes = computed(() => props.stage.members.map(member => props.nodes.get(keyOf(member))))
const nodeType = computed(() => memberNodes.value.find(node => node?.node_type)?.node_type)
const executor = computed(() => [...new Set(memberNodes.value.map(node => node?.executor_label).filter(Boolean))].join('、'))
const rows = computed<SourceRow[]>(() => props.stage.members.map(member => {
  const key = keyOf(member)
  const node = props.nodes.get(key)
  return { key, member, name: node?.name || member.node_id, template_name: node?.template_name || props.templates.get(member.template_id) || String(member.template_id), canSplit: Boolean(node && props.stage.members.length > 1), targets: props.editable ? props.targets(props.stage, member) : [] }
}))
</script>

<style scoped>
.stage-card { position: relative; display: flex; align-items: flex-start; gap: var(--spacing-3); margin-bottom: var(--spacing-2); border: var(--ui-control-border-width) solid var(--color-line-divider); }
.stage-card > .stage-card__handle { position: absolute; inset: var(--spacing-1) 0 auto; height: var(--performance-icon-size); }
.stage-card__icon { display: grid; place-items: center; flex: none; width: var(--performance-cycle-stage-icon-tile-size); height: var(--performance-cycle-stage-icon-tile-size); border-radius: var(--radius-lg); background: var(--ui-page-background); color: var(--perf-b-500); }
.stage-card__icon:empty { display: none; }
.stage-card__icon :deep(.stage-icon) { width: var(--performance-cycle-stage-icon-size); height: var(--performance-cycle-stage-icon-size); }
.stage-card__body { flex: 1; min-width: 0; }
.stage-card__head { display: flex; align-items: center; justify-content: space-between; gap: var(--spacing-2); }
.stage-card__heading { min-width: 0; overflow-wrap: anywhere; }
.stage-card__toggle { flex: none; }
.stage-card__meta { display: flex; align-items: center; flex-wrap: wrap; gap: var(--spacing-2); color: var(--perf-n-600); }
.stage-card__divider { flex: none; width: var(--ui-control-border-width); height: var(--spacing-3); background: var(--color-border); }
.stage-card__details { display: grid; min-width: 0; gap: var(--spacing-2); margin-top: var(--spacing-3); color: var(--color-text-secondary); }
.stage-card__name { width: 100%; min-width: 0; height: var(--performance-control-height); box-sizing: border-box; padding-inline: var(--spacing-3); border: var(--ui-control-border-width) solid var(--color-line-control); border-radius: var(--performance-control-radius); background: var(--color-surface-card); color: var(--color-text-primary); font: inherit; }
.stage-card__name:focus { border-color: var(--color-primary); outline: none; }
.stage-card__name[aria-invalid="true"] { border-color: var(--performance-field-error-color); }
.stage-card__error { color: var(--performance-field-error-color); }
.stage-card__sources { --ui-surface-background: var(--ui-page-background); --ui-table-row-height: auto; --ui-table-header-height: auto; --ui-table-border-color: var(--perf-n-300); --ui-table-header-background: var(--ui-page-background); --ui-table-row-hover-background: var(--ui-page-background); min-width: 0; overflow: hidden; padding: var(--spacing-1) var(--spacing-5) 0; border-radius: var(--radius-lg); background: var(--ui-page-background); }
.stage-card__sources :deep(.ui-table__grid) { border-top: 0; }
.stage-card__sources :deep(.ui-table__cell) { padding: var(--spacing-3) 0; }
.stage-card__sources :deep(tbody tr:last-child td) { border-bottom: 0; }
</style>
