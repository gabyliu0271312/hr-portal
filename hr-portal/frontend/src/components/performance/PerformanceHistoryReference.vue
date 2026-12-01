<template>
  <UiSurface class="history-reference" radius="all" min-width="0" padding="var(--spacing-4) var(--spacing-5)">
    <h2>{{ title }}</h2>
    <p v-if="loading" role="status">正在加载绩效信息…</p>
    <p v-else-if="error" role="alert">{{ error }} <UiButton v-if="retry" variant="link" @click="load">重试</UiButton></p>
    <p v-else-if="!records.length">暂无历史绩效信息</p>
    <article v-for="record in records" :key="record.opening_id" class="history-record">
      <header class="history-record__header">
        <strong>{{ record.cycle_name }}</strong>
        <span>{{ formatDate(record.start_at) }} ~ {{ formatDate(record.end_at) }}</span>
        <UiButton v-if="record.detail" class="history-record__detail" variant="link" @click="detail = record.detail">详情</UiButton>
      </header>
      <dl class="history-record__ratings">
        <div v-for="(rating, index) in record.ratings" :key="index">
          <dt>{{ rating.name }}</dt>
          <dd>{{ rating.value }}</dd>
        </div>
      </dl>
    </article>
    <HistoricalResultDrawer v-if="detail" :key="detail.root_review_id" :model-value="true" readonly :detail-loader="loadDetail" @update:model-value="detail = null" />
  </UiSurface>
</template>

<script setup lang="ts">
import { defineAsyncComponent, onBeforeUnmount, ref, watch } from 'vue'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { performanceReviewApi, resultViewApi, type PerformanceReferenceRecord } from '@/api/performance'
import UiSurface from '../ui/UiSurface.vue'
import UiButton from '../ui/UiButton.vue'

const HistoricalResultDrawer = defineAsyncComponent(() => import('./PerformanceReviewEvaluationDrawer.vue'))
const props = defineProps<{ title: string; taskId: number; employeeNo: string }>()
const records = ref<PerformanceReferenceRecord[]>([])
const detail = ref<PerformanceReferenceRecord['detail']>(null)
const loading = ref(false)
const error = ref('')
const retry = ref(false)
let request = 0
const formatter = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' })
const formatDate = (value: string) => formatter.format(new Date(value))

async function load() {
  const current = ++request
  records.value = []
  detail.value = null
  loading.value = true
  error.value = ''
  retry.value = false
  try {
    const result = await performanceReviewApi.performanceReference(props.taskId)
    if (current === request) records.value = result.records
  } catch (response) {
    if (current !== request) return
    const status = (response as { response?: { status?: number } })?.response?.status
    retry.value = status !== 403 && status !== 404
    error.value = retry.value ? '绩效信息加载失败' : '绩效信息不可查看'
  } finally {
    if (current === request) loading.value = false
  }
}
function loadDetail(tab?: string) {
  const target = detail.value!
  return resultViewApi.detail('team', target.cycle_id, target.project_id, props.employeeNo, target.root_review_id, tab || '')
}
watch(() => [props.taskId, props.employeeNo], load, { immediate: true })
watch(employeeSwitchEpoch, () => {
  ++request
  records.value = []
  detail.value = null
  loading.value = false
  error.value = '绩效信息不可查看'
  retry.value = false
}, { flush: 'sync' })
onBeforeUnmount(() => { ++request })
</script>

<style scoped>
.history-reference { flex: 1 0 auto; min-width: 0; box-sizing: border-box; color: var(--color-text-primary); font-size: var(--font-size-md); line-height: var(--performance-settings-help-line-height); overflow-wrap: anywhere; }
.history-reference h2 { margin: 0 0 var(--spacing-3); font-size: var(--font-size-lg); line-height: var(--performance-header-title-line-height); font-weight: var(--font-weight-semibold); }
.history-reference > p { margin: 0; color: var(--color-text-secondary); }
.history-record { overflow: hidden; border-radius: var(--radius-lg); padding-bottom: var(--spacing-3); }
.history-record__header { display: flex; flex-wrap: wrap; align-items: center; gap: var(--spacing-3); padding: var(--performance-reference-record-padding); background: var(--performance-prompt-info-background); line-height: var(--performance-button-line-height); }
.history-record__header span { color: var(--color-text-secondary); }
.history-record__detail { margin-inline-start: auto; color: var(--color-primary); }
.history-record__ratings { display: flex; flex-wrap: wrap; gap: var(--spacing-3) var(--spacing-5); margin: 0; padding: var(--spacing-3) var(--spacing-4); }
.history-record__ratings div { display: flex; gap: var(--spacing-2); }
.history-record__ratings dd { margin: 0; }
</style>
