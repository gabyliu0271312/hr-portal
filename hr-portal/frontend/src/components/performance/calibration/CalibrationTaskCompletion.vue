<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { isCancel } from 'axios'
import type { PerformanceDistributionTips } from '@/api/performance'
import { performanceCalibrationApi, type PerformanceCalibrationTaskScope } from '@/api/performanceCalibration'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceDistributionTipsPanel from '../PerformanceDistributionTips.vue'
import PerformanceConfirmDialog from '../PerformanceConfirmDialog.vue'

const props = defineProps<{ scope: PerformanceCalibrationTaskScope; distributionTips: PerformanceDistributionTips | null }>()
const emit = defineEmits<{ completed: []; busy: [value: boolean]; 'refresh-distribution': [] }>()
const visible = ref(false), busy = ref(false), error = ref('')
const tips = ref<PerformanceDistributionTips | null>(null), missingCount = ref(0)
const completed = ref(false), latestBlock = ref(false)
let sequence = 0
const isComplete = computed(() => completed.value || props.scope.status === 'completed')
const violations = computed(() => tips.value?.rules.flatMap(rule => rule.conditions.filter(condition => condition.violated)) ?? [])
const blocked = computed(() => latestBlock.value || violations.value.some(condition => condition.control_mode === 'HARD'))
const softViolation = computed(() => violations.value.some(condition => condition.control_mode === 'SOFT'))
const missing = computed(() => blocked.value ? 0 : missingCount.value)
const title = computed(() => blocked.value ? `不符合强制分布${softViolation.value ? '和建议分布' : ''}规则，请调整后重新提交` : '确定要完成校准吗？')
const description = computed(() => !blocked.value && !missing.value && !softViolation.value ? '完成后，系统将不再提醒校准，但仍可在校准截止前修改任务内所有人员的评估结果。' : '')

function statusOf(cause: unknown) {
  return (cause as { response?: { status?: number } })?.response?.status
}
function failure(cause: unknown, fallback: string) {
  const status = statusOf(cause)
  return status === 403 ? '你没有完成此任务的权限。' : status === 404 ? '当前校准任务已失效，请刷新页面。' : fallback
}
function finish(request: number) {
  completed.value = true; visible.value = false
  void nextTick(() => { if (request === sequence) emit('completed') })
}
async function inspect() {
  const distribution = props.distributionTips
  if (busy.value || visible.value || isComplete.value || props.scope.read_only || !distribution) return
  const request = ++sequence
  busy.value = true; error.value = ''; latestBlock.value = false
  try {
    const result = await performanceCalibrationApi.missingResults(props.scope)
    if (request !== sequence) return
    if (result.completed) { finish(request); return }
    if (!result.started) { error.value = '当前校准任务尚未开始。'; return }
    tips.value = distribution
    missingCount.value = result.missing_result_count
    visible.value = true
  } catch (cause) {
    if (request === sequence && !isCancel(cause)) error.value = failure(cause, '查询缺绩效人数失败，请重试。')
  } finally {
    if (request === sequence) busy.value = false
  }
}
function close() {
  if (busy.value) return
  visible.value = false
  if (blocked.value) emit('refresh-distribution')
}
async function confirm() {
  if (blocked.value) { close(); return }
  if (busy.value || !visible.value || props.scope.read_only || isComplete.value) return
  const request = ++sequence
  const scope = props.scope
  visible.value = false; busy.value = true; error.value = ''
  try {
    const result = await performanceCalibrationApi.confirm(scope)
    if (request !== sequence) return
    if (result.completed) { finish(request); return }
    if (result.blocked_reason === 'CALIBRATION_DISTRIBUTION_VIOLATED') {
      latestBlock.value = true
      tips.value = result.distribution_tips ?? null
      visible.value = true
    } else {
      error.value = result.blocked_reason === 'SUBMISSION_NOT_ALLOWED' ? '当前校准任务尚未开始。' : '任务尚未完成，请重试。'
    }
  } catch (cause) {
    if (request !== sequence || isCancel(cause)) return
    const status = statusOf(cause)
    if (!status || status === 408 || status >= 500) {
      try {
        const state = await performanceCalibrationApi.missingResults(scope)
        if (request !== sequence) return
        if (state.completed) { finish(request); return }
      } catch (readError) {
        if (request === sequence && !isCancel(readError)) error.value = failure(readError, '查询缺绩效人数失败，请重试。')
        return
      }
    }
    error.value = failure(cause, '完成校准失败，请重试。')
  } finally { if (request === sequence) busy.value = false }
}
watch([() => props.scope.project_id, () => props.scope.node_id, () => props.scope.phase_id, () => props.scope.scope_key, () => props.scope.read_only, employeeSwitchEpoch], () => {
  ++sequence
  visible.value = false; busy.value = false; completed.value = false; tips.value = null; latestBlock.value = false; missingCount.value = 0; error.value = ''
}, { flush: 'sync' })
watch(() => props.scope, () => { completed.value = false })
onBeforeUnmount(() => { ++sequence })
</script>

<template>
  <div v-if="!isComplete" class="calibration-completion-entry">
    <UiButton variant="primary" :disabled="scope.read_only || !distributionTips" @click="inspect">完成校准</UiButton>
    <p v-if="!visible && error" role="alert">{{ error }}</p>
  </div>
  <PerformanceConfirmDialog v-if="visible" :model-value="visible" appearance="calibration-completion" :message="title" :description="description" confirm-variant="primary" cancel-text="取消" :show-cancel="!blocked" :confirm-text="blocked ? '继续校准' : '确定'" @update:model-value="close" @confirm="confirm">
    <template v-if="missing || blocked || softViolation" #check>
      <p v-if="missing" class="calibration-completion-missing">有<span>{{ missing }}</span>名员工没有绩效结果</p>
      <PerformanceDistributionTipsPanel v-if="blocked || softViolation" :tips="tips" completion />
    </template>
  </PerformanceConfirmDialog>
</template>

<style scoped>
.calibration-completion-entry { display: flex; flex-direction: column; align-items: flex-end; gap: var(--spacing-1); }
.calibration-completion-entry p { margin: 0; font-size: var(--font-size-sm); color: var(--color-text-secondary); }
.calibration-completion-entry [role='alert'] { color: var(--color-danger); }
.calibration-completion-missing { margin: 0; line-height: var(--performance-button-line-height); font-size: var(--font-size-md); }
.calibration-completion-missing:not(:last-child) { margin-bottom: var(--spacing-3); }
.calibration-completion-missing span { margin-inline: calc(var(--spacing-1) / 2); color: var(--color-action-primary); }
</style>
