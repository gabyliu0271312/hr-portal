<template>
  <PerformanceReferenceDetailHistory :title="title" :source="source" :records="records" :ongoing-records="ongoingRecords">
    <template v-if="loading || error" #empty>
      <p v-if="loading" class="history-reference__empty" role="status">正在加载绩效信息…</p>
      <p v-else class="history-reference__empty" role="alert">{{ error }} <UiButton v-if="retry" variant="link" @click="load">重试</UiButton></p>
    </template>
  </PerformanceReferenceDetailHistory>
</template>

<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import { performanceReviewApi, type PerformanceOngoingReferenceRecord, type PerformanceReferenceRecord } from '@/api/performance'
import { getManagementPerformanceReference, type PerformanceReferenceSource } from '@/api/performanceReferenceDetail'
import UiButton from '../ui/UiButton.vue'
import PerformanceReferenceDetailHistory from './PerformanceReferenceDetailHistory.vue'

const props = defineProps<{ title: string; source: PerformanceReferenceSource; employeeNo: string }>()
const records = ref<PerformanceReferenceRecord[]>([])
const ongoingRecords = ref<PerformanceOngoingReferenceRecord[]>([])
const loading = ref(false)
const error = ref('')
const retry = ref(false)
let request = 0

async function load() {
  const current = ++request
  records.value = []
  ongoingRecords.value = []
  loading.value = true
  error.value = ''
  retry.value = false
  try {
    const result: { records: PerformanceReferenceRecord[]; ongoing_records?: PerformanceOngoingReferenceRecord[] } = typeof props.source === 'object'
      ? await getManagementPerformanceReference(props.source)
      : await performanceReviewApi.performanceReference(Number(props.source))
    if (current === request) {
      records.value = result.records
      ongoingRecords.value = result.ongoing_records ?? []
    }
  } catch (response) {
    if (current !== request) return
    const status = (response as { response?: { status?: number } })?.response?.status
    retry.value = status !== 403 && status !== 404 && status !== 422
    error.value = retry.value ? '绩效信息加载失败' : '绩效信息不可查看'
  } finally {
    if (current === request) loading.value = false
  }
}
watch([() => JSON.stringify(props.source), () => props.employeeNo], load, { immediate: true })
watch(employeeSwitchEpoch, () => {
  ++request
  records.value = []
  ongoingRecords.value = []
  loading.value = false
  error.value = '绩效信息不可查看'
  retry.value = false
}, { flush: 'sync' })
onBeforeUnmount(() => { ++request })
</script>
