<template>
  <div class="project-time-settings" aria-label="起止时间">
    <div v-if="loading" class="time-state" role="status">正在加载流程节点...</div>
    <div v-else-if="error" class="time-state time-state--error" role="alert">{{ error }}</div>
    <div v-else-if="!nodes.length" class="time-state">当前绩效模板暂无流程环节</div>
    <article v-for="node in nodes" v-else :key="nodeKey(node)" class="time-node-card">
      <header class="time-node-header">
        <span class="time-node-icon" aria-hidden="true"><PerformanceWorkflowStageIcon :type="node.node_type" /></span>
        <div class="time-node-heading">
          <h2>{{ node.name }}</h2>
          <UiTag v-if="isDeadlinePassed(node)" class="time-node-deadline" variant="neutral-filled" size="xs" muted>已截止</UiTag>
          <UiTag v-else-if="isNodeActive(node)" variant="blue" size="xs">进行中</UiTag>
          <UiTag v-else size="xs" muted>未开始</UiTag>
        </div>
      </header>
      <div v-if="node.node_type === 'result_view'" class="time-fields time-fields--result-view">
        <PerformanceFormItem label="查看结果开始时间" required :invalid="Boolean(startError(timeFor(node).start_at))" :error-message="startError(timeFor(node).start_at)" :error-id="`${nodeKey(node)}-start-error`">
          <PerformanceDateTimeField :model-value="timeFor(node).start_at" :input-id="`${nodeKey(node)}-start`" time-role="start" required :disabled="isStartLocked(node)" :invalid="Boolean(startError(timeFor(node).start_at))" :described-by="startError(timeFor(node).start_at) ? `${nodeKey(node)}-start-error` : ''" @input="timeFor(node).start_at = inputValue($event)" @update:model-value="timeFor(node).start_at = $event" />
        </PerformanceFormItem>
        <p class="time-help">由管理员人员开通后，被评估人立即收到绩效结果</p>
        <PerformanceFormItem label="发起复议截止时间" required :invalid="Boolean(deadlineError(node))" :error-message="deadlineError(node)" :error-id="`${nodeKey(node)}-deadline-error`">
          <PerformanceDateTimeField :model-value="timeFor(node).appeal_deadline || ''" :input-id="`${nodeKey(node)}-appeal-deadline`" time-role="end" required :invalid="Boolean(deadlineError(node))" :described-by="deadlineError(node) ? `${nodeKey(node)}-deadline-error` : ''" @input="timeFor(node).appeal_deadline = inputValue($event)" @update:model-value="timeFor(node).appeal_deadline = $event" />
        </PerformanceFormItem>
      </div>
      <div v-else-if="node.node_type === 'result_reconsideration'" class="time-fields time-fields--single">
        <PerformanceFormItem label="处理复议截止时间" required :invalid="Boolean(deadlineError(node))" :error-message="deadlineError(node)" :error-id="`${nodeKey(node)}-deadline-error`">
          <PerformanceDateTimeField :model-value="timeFor(node).end_at" :input-id="`${nodeKey(node)}-end`" time-role="end" required :invalid="Boolean(deadlineError(node))" :described-by="deadlineError(node) ? `${nodeKey(node)}-deadline-error` : ''" @input="timeFor(node).end_at = inputValue($event)" @update:model-value="timeFor(node).end_at = $event" />
        </PerformanceFormItem>
      </div>
      <div v-else-if="node.node_type === 'calibration' && phasesFor(node).length" class="calibration-time-phases">
        <section v-for="(phase, index) in phasesFor(node)" :key="calibrationPhaseKey(phase, index)" class="calibration-time-phase" :aria-label="`${node.name}第 ${index + 1} 阶段`">
          <h3>第 {{ index + 1 }} 阶段</h3>
          <div class="time-fields">
            <PerformanceFormItem label="开始时间" required :invalid="Boolean(startError(phaseTimeFor(node, phase, index).start_at))" :error-message="startError(phaseTimeFor(node, phase, index).start_at)" :error-id="`${nodeKey(node)}-${calibrationPhaseKey(phase, index)}-start-error`">
              <PerformanceDateTimeField :model-value="phaseTimeFor(node, phase, index).start_at" :input-id="`${nodeKey(node)}-${calibrationPhaseKey(phase, index)}-start`" :aria-label="`${node.name}第 ${index + 1} 阶段开始时间`" time-role="start" required :disabled="isStartLocked(node, calibrationPhaseKey(phase, index))" :invalid="Boolean(startError(phaseTimeFor(node, phase, index).start_at))" :described-by="startError(phaseTimeFor(node, phase, index).start_at) ? `${nodeKey(node)}-${calibrationPhaseKey(phase, index)}-start-error` : ''" @input="phaseTimeFor(node, phase, index).start_at = inputValue($event)" @update:model-value="phaseTimeFor(node, phase, index).start_at = $event" />
            </PerformanceFormItem>
            <PerformanceFormItem label="截止时间" required :invalid="Boolean(phaseDeadlineError(node, phase, index))" :error-message="phaseDeadlineError(node, phase, index)" :error-id="`${nodeKey(node)}-${calibrationPhaseKey(phase, index)}-error`">
              <PerformanceDateTimeField :model-value="phaseTimeFor(node, phase, index).end_at" :input-id="`${nodeKey(node)}-${calibrationPhaseKey(phase, index)}-end`" :aria-label="`${node.name}第 ${index + 1} 阶段截止时间`" time-role="end" required :invalid="Boolean(phaseDeadlineError(node, phase, index))" :described-by="phaseDeadlineError(node, phase, index) ? `${nodeKey(node)}-${calibrationPhaseKey(phase, index)}-error` : ''" @input="phaseTimeFor(node, phase, index).end_at = inputValue($event)" @update:model-value="phaseTimeFor(node, phase, index).end_at = $event" />
            </PerformanceFormItem>
          </div>
        </section>
      </div>
      <div v-else class="time-fields">
        <PerformanceFormItem label="开始时间" required :invalid="Boolean(startError(timeFor(node).start_at))" :error-message="startError(timeFor(node).start_at)" :error-id="`${nodeKey(node)}-start-error`">
          <PerformanceDateTimeField :model-value="timeFor(node).start_at" :input-id="`${nodeKey(node)}-start`" time-role="start" required :disabled="isStartLocked(node)" :invalid="Boolean(startError(timeFor(node).start_at))" :described-by="startError(timeFor(node).start_at) ? `${nodeKey(node)}-start-error` : ''" @input="timeFor(node).start_at = inputValue($event)" @update:model-value="timeFor(node).start_at = $event" />
        </PerformanceFormItem>
        <PerformanceFormItem label="截止时间" required :invalid="Boolean(deadlineError(node))" :error-message="deadlineError(node)" :error-id="`${nodeKey(node)}-deadline-error`" :warning="communicationWarning(node)" :warning-id="`${nodeKey(node)}-deadline-warning`">
          <PerformanceDateTimeField :model-value="timeFor(node).end_at" :input-id="`${nodeKey(node)}-end`" time-role="end" required :invalid="Boolean(deadlineError(node))" :described-by="deadlineError(node) ? `${nodeKey(node)}-deadline-error` : communicationWarning(node) ? `${nodeKey(node)}-deadline-warning` : ''" @input="timeFor(node).end_at = inputValue($event)" @update:model-value="timeFor(node).end_at = $event" />
        </PerformanceFormItem>
      </div>
    </article>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { PerformanceProjectFlowSettings, PerformanceProjectNodeTime, PerformanceWorkflowNode } from '@/api/performance'
import UiTag from '@/components/ui/UiTag.vue'
import { calibrationPhaseKey, projectStartLocked, projectStartTimeError, projectTimeFieldErrors, projectTimeTimestamp, syncCalibrationPhaseTimes } from './performanceProjectCalibration'
import PerformanceFormItem from './PerformanceFormItem.vue'
import PerformanceDateTimeField from './PerformanceDateTimeField.vue'
import PerformanceWorkflowStageIcon from '@/views/performance/PerformanceWorkflowStageIcon.vue'

const props = withDefaults(defineProps<{
  nodes: PerformanceWorkflowNode[]
  nodeSettings?: PerformanceProjectFlowSettings['node_settings']
  modelValue?: Record<string, PerformanceProjectNodeTime>
  projectStatus?: string
  baselineFlowSettings?: PerformanceProjectFlowSettings
  showValidation?: boolean
  loading?: boolean
  error?: string
}>(), { modelValue: () => ({}), nodeSettings: () => ({}), projectStatus: 'DRAFT', showValidation: false, loading: false, error: '' })
const emit = defineEmits<{ 'update:modelValue': [value: Record<string, PerformanceProjectNodeTime>] }>()
const draft = ref<Record<string, PerformanceProjectNodeTime>>(cloneTimes(props.modelValue))
props.nodes.forEach(ensureNode)
syncCalibrationPhaseTimes(props.nodeSettings, draft.value)
const lastEmitted = ref(JSON.stringify(draft.value))
const clock = ref(Date.now())
const clockTimer = setInterval(() => { clock.value = Date.now() }, 1000)
onBeforeUnmount(() => clearInterval(clockTimer))

const resultViewStart = computed(() => {
  const view = props.nodes.find(node => node.node_type === 'result_view')
  return projectTimeTimestamp(view ? draft.value[nodeKey(view)]?.start_at : undefined)
})

function isDeadlinePassed(node: PerformanceWorkflowNode) {
  const time = timeFor(node)
  return projectTimeTimestamp(node.node_type === 'result_view' ? time.appeal_deadline : time.end_at) <= clock.value
}

function isNodeActive(node: PerformanceWorkflowNode) {
  return props.projectStatus === 'STARTED' && projectTimeTimestamp(timeFor(node).start_at) <= clock.value
}

function communicationWarning(node: PerformanceWorkflowNode) {
  return node.node_type === 'result_communication' && resultViewStart.value < projectTimeTimestamp(timeFor(node).end_at)
    ? '此截止时间晚于查看绩效结果的开始时间，绩效结果可能在本环节截止前开通'
    : ''
}

function isStartLocked(node: PerformanceWorkflowNode, phaseId?: string) {
  const time = phaseId ? timeFor(node).phase_times?.[phaseId] : timeFor(node)
  return projectStartLocked(props.projectStatus, time?.start_at, clock.value, props.baselineFlowSettings, nodeKey(node), phaseId)
}

function cloneTimes(value?: Record<string, PerformanceProjectNodeTime>) { return JSON.parse(JSON.stringify(value || {})) as Record<string, PerformanceProjectNodeTime> }
function nodeKey(node: PerformanceWorkflowNode) { return node.node_id || `${node.node_type}-${node.order}` }
function defaultTime(node: PerformanceWorkflowNode): PerformanceProjectNodeTime {
  return { start_at: '', end_at: '', appeal_deadline: node.node_type === 'result_view' ? '' : undefined }
}
function ensureNode(node: PerformanceWorkflowNode) {
  const key = nodeKey(node)
  if (!draft.value[key]) draft.value[key] = defaultTime(node)
  const value = draft.value[key]
  value.start_at ??= ''
  value.end_at ??= ''
  if (node.node_type === 'result_view') value.appeal_deadline ??= ''
}
function phasesFor(node: PerformanceWorkflowNode) { return props.nodeSettings[nodeKey(node)]?.calibration?.phases || [] }
function phaseTimeFor(node: PerformanceWorkflowNode, phase: ReturnType<typeof phasesFor>[number], index: number) {
  return timeFor(node).phase_times![calibrationPhaseKey(phase, index)]
}
function inputValue(event: Event) { return (event.target as HTMLInputElement).value.replace(/^(\d{4}-\d{2}-\d{2}) /, '$1T') }
function startError(value?: string) { return projectStartTimeError(value, props.showValidation) }
function fieldErrors(node: PerformanceWorkflowNode, phaseId?: string) {
  return projectTimeFieldErrors(props.nodes, { node_settings: props.nodeSettings, node_times: draft.value }, node, clock.value, props.projectStatus, props.baselineFlowSettings, props.showValidation, phaseId)
}
function phaseDeadlineError(node: PerformanceWorkflowNode, phase: ReturnType<typeof phasesFor>[number], index: number) {
  return fieldErrors(node, calibrationPhaseKey(phase, index)).end
}
function deadlineError(node: PerformanceWorkflowNode) { return fieldErrors(node).end }
function ensureAllNodes() { props.nodes.forEach(ensureNode); syncCalibrationPhaseTimes(props.nodeSettings, draft.value) }
function timeFor(node: PerformanceWorkflowNode) { ensureNode(node); return draft.value[nodeKey(node)] }
watch(() => [props.nodes, props.nodeSettings], ensureAllNodes, { deep: true, immediate: true })
watch(() => props.modelValue, value => { const next = JSON.stringify(value || {}); if (next !== lastEmitted.value) { draft.value = cloneTimes(value); ensureAllNodes(); lastEmitted.value = JSON.stringify(draft.value) } }, { deep: true })
watch(draft, value => { syncCalibrationPhaseTimes(props.nodeSettings, value); const next = JSON.stringify(value); if (next === lastEmitted.value) return; lastEmitted.value = next; emit('update:modelValue', cloneTimes(value)) }, { deep: true })
</script>

<style scoped>
.project-time-settings { display: grid; width: 100%; gap: var(--spacing-4); }
.time-state { padding: var(--spacing-7); color: var(--performance-text-secondary); text-align: center; }
.time-state--error { color: var(--performance-field-error-color); }
.time-node-card { width: 100%; box-sizing: border-box; padding: var(--spacing-6) var(--spacing-7); border-radius: var(--radius-lg); background: var(--color-surface-card); box-shadow: var(--performance-content-surface-shadow); }
.time-node-header { display: flex; align-items: center; gap: var(--spacing-3); }
.time-node-icon { display: flex; flex: 0 0 var(--spacing-8); align-items: center; justify-content: center; height: var(--spacing-8); border-radius: var(--radius-lg); background: var(--perf-n-100); color: var(--color-primary); }
.time-node-icon :deep(.stage-icon) { width: var(--spacing-6); height: var(--spacing-6); }
.time-node-heading { display: flex; flex-wrap: wrap; align-items: center; gap: var(--spacing-1); }
.time-node-heading h2, .calibration-time-phase h3 { margin: 0; color: var(--color-text-primary); font-size: var(--font-size-md); font-weight: var(--font-weight-semibold); line-height: var(--performance-input-line-height); }
.time-fields { display: grid; align-items: start; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: var(--spacing-5); margin: var(--spacing-5) 0 0 calc(var(--spacing-8) + var(--spacing-3)); }
.time-fields--result-view, .time-fields--single { grid-template-columns: minmax(0, 1fr); }
.time-fields--result-view { gap: 0; }
.time-fields--result-view .time-help { margin: var(--spacing-1) 0 var(--spacing-5); color: var(--performance-text-secondary); font-size: var(--font-size-md); line-height: var(--performance-input-line-height); }
.calibration-time-phases { margin: var(--spacing-4) 0 0 calc(var(--spacing-8) + var(--spacing-3)); }
.calibration-time-phase + .calibration-time-phase { margin-top: var(--spacing-3); }
.calibration-time-phase h3 { margin-bottom: var(--spacing-2); }
.calibration-time-phase .time-fields { margin: 0; }
.time-fields :deep(.performance-form-item) { margin-bottom: 0; }
.time-fields :deep(.performance-form-item__warning) { max-width: var(--performance-project-time-warning-max-width); }
.project-time-settings :deep(.performance-date-time-field__input:disabled) { background: var(--color-surface-disabled); }
.project-time-settings :deep(.performance-date-time-field__trigger:disabled) { background: transparent; color: var(--performance-button-link-disabled-color); opacity: initial; }
@media (max-width: 50em) {
  .time-node-card { padding: var(--spacing-5); }
  .time-fields { grid-template-columns: minmax(0, 1fr); margin-left: 0; }
  .calibration-time-phases { margin-left: 0; }
}
</style>
