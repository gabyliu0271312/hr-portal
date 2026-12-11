<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Document } from '@element-plus/icons-vue'
import { performanceReviewRelationsApi, type ReviewRelationFilters, type ReviewRelationLog, type ReviewRelationPage } from '@/api/performanceReviewRelations'
import { downloadBlob } from '@/utils/downloadBlob'
import CycleReviewRelationFilters from '@/components/performance/CycleReviewRelationFilters.vue'
import CycleReviewRelationGrid from '@/components/performance/CycleReviewRelationGrid.vue'
import CycleReviewRelationImportDialog from '@/components/performance/CycleReviewRelationImportDialog.vue'
import PerformanceExportIcon from '@/components/performance/PerformanceExportIcon.vue'
import PerformanceImportIcon from '@/components/performance/PerformanceImportIcon.vue'
import PerformanceLineTabs from '@/components/performance/PerformanceLineTabs.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiFullScreenModal from '@/components/ui/UiFullScreenModal.vue'
import UiListToolbar from '@/components/ui/UiListToolbar.vue'
import UiSurface from '@/components/ui/UiSurface.vue'

const route = useRoute()
const router = useRouter()
const cycleId = computed(() => Number(route.params.cycleId))
const showLogs = computed(() => route.query.view === 'log')
const tabs = [{ key: 'pdt_manager', label: '直属项目上级' }]
const pageSize = 20
const filters = ref<ReviewRelationFilters>({})
const relationPage = ref(1)
const logPage = ref(1)
const relations = shallowRef<ReviewRelationPage>()
const logs = shallowRef<{ items: ReviewRelationLog[]; total: number }>()
const refresh = ref(0)
const loading = ref(true)
const error = ref('')
const importOpen = ref(false)
const exporting = ref(false)
const exportError = ref('')
const notice = ref('')
let exportVersion = 0

watch(cycleId, () => {
  relations.value = undefined
  logs.value = undefined
  filters.value = {}
  relationPage.value = 1
  logPage.value = 1
  importOpen.value = false
  notice.value = ''
  exportError.value = ''
  exporting.value = false
  exportVersion++
})
onBeforeUnmount(() => { exportVersion++ })

watch([cycleId, showLogs, relationPage, logPage, filters, refresh], async ([id, history, listPage, recordPage, applied], _, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  error.value = ''
  loading.value = true
  try {
    if (!Number.isSafeInteger(id) || id <= 0) {
      error.value = '缺少有效的绩效周期'
      return
    }
    if (history) {
      const data = await performanceReviewRelationsApi.logs(id, { page: recordPage, page_size: pageSize }, controller.signal)
      if (!controller.signal.aborted) logs.value = data
    } else {
      const data = await performanceReviewRelationsApi.list(id, { ...applied, page: listPage, page_size: pageSize }, controller.signal)
      if (!controller.signal.aborted) relations.value = data
    }
  } catch (failure) {
    if (controller.signal.aborted) return
    const status = (failure as { response?: { status?: number } })?.response?.status
    if (status === 403 || status === 404) {
      relations.value = undefined
      logs.value = undefined
      importOpen.value = false
    }
    error.value = status === 403 ? '无权查看该周期的评估关系' : status === 404 ? '绩效周期不存在' : `${history ? '导入记录' : '评估关系'}加载失败，请稍后重试`
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })

function applyFilters(value: ReviewRelationFilters) {
  filters.value = value
  relationPage.value = 1
  exportError.value = ''
}
function openLogs() {
  logPage.value = 1
  void router.push({ query: { ...route.query, tab: 'pdt_manager', view: 'log' } })
}
function goBack() {
  if (!showLogs.value) {
    void router.push({ name: 'PerformanceCycles' })
    return
  }
  const query = { ...route.query }
  delete query.view
  if (router.options.history.state.back === router.resolve({ query }).fullPath) router.back()
  else void router.replace({ query })
}
function onImported(count: number) {
  notice.value = `导入成功，已处理 ${count} 行`
  relationPage.value = 1
  refresh.value++
}
async function exportRelations() {
  if (exporting.value || !relations.value || error.value) return
  const current = ++exportVersion
  exporting.value = true
  exportError.value = ''
  try {
    const workbook = await performanceReviewRelationsApi.export(cycleId.value, filters.value)
    if (current === exportVersion) downloadBlob(workbook, '直属项目上级评估关系.xlsx')
  } catch {
    if (current === exportVersion) exportError.value = '导出失败，请稍后重试'
  } finally {
    if (current === exportVersion) exporting.value = false
  }
}
</script>

<template>
  <UiFullScreenModal :title="showLogs ? '导入记录' : '评估关系管理'" :show-footer="false" @back="goBack">
    <template #subtitle><template v-if="showLogs">评估角色：直属项目上级</template></template>
    <div class="cycle-review-relation">
      <PerformanceLineTabs v-if="!showLogs" model-value="pdt_manager" :tabs="tabs" label="评估角色" flush evaluation />
      <UiSurface radius="all" min-width="0" shadow class="cycle-review-relation__surface">
        <UiListToolbar v-if="!showLogs && (relations || loading)" :inert="!relations || undefined" keyword="" :show-search="false" wrap gap="var(--spacing-3)">
          <template #left><strong>手动导入</strong></template>
          <template #actions>
            <CycleReviewRelationFilters :model-value="filters" :options="relations?.options ?? { projects: [], members: [], managers: [] }" @update:model-value="applyFilters" />
            <UiButton variant="secondary" :loading="exporting" :disabled="!!error" @click="exportRelations"><PerformanceExportIcon />导出</UiButton>
            <UiButton variant="secondary" @click="openLogs"><Document class="cycle-review-relation__icon" aria-hidden="true" />查看导入记录</UiButton>
            <UiButton variant="primary" :disabled="!relations?.can_import || !!error" :title="relations?.can_import ? undefined : '当前周期不可导入关系'" @click="importOpen = true"><PerformanceImportIcon />导入</UiButton>
          </template>
        </UiListToolbar>
        <p v-if="!showLogs && notice" class="cycle-review-relation__message" role="status">{{ notice }}</p>
        <p v-if="!showLogs && exportError" class="cycle-review-relation__message cycle-review-relation__message--error" role="alert">{{ exportError }}</p>
        <CycleReviewRelationGrid v-if="showLogs" kind="logs" :rows="logs?.items ?? []" :total="logs?.total ?? 0" :page="logPage" :page-size="pageSize" :loading="loading" :error="error" @page="logPage = $event" @retry="refresh++" />
        <CycleReviewRelationGrid v-else kind="relations" :rows="relations?.items ?? []" :total="relations?.total ?? 0" :page="relationPage" :page-size="pageSize" :loading="loading" :error="error" @page="relationPage = $event" @retry="refresh++" />
      </UiSurface>
    </div>
    <CycleReviewRelationImportDialog v-model="importOpen" :cycle-id="cycleId" @imported="onImported" />
  </UiFullScreenModal>
</template>

<style scoped>
.cycle-review-relation { flex: 1; min-width: 0; padding: 0 var(--performance-review-surface-inset); }
.cycle-review-relation__surface { margin-top: var(--spacing-3); }
.cycle-review-relation__surface > .list-toolbar[inert] { visibility: hidden; }
.cycle-review-relation__surface :deep(.toolbar-actions) { flex: 0 1 auto; flex-wrap: wrap; min-width: 0; }
.cycle-review-relation__icon { width: var(--performance-filter-icon-size); height: var(--performance-filter-icon-size); }
.cycle-review-relation__message { margin: 0 0 var(--spacing-3); color: var(--color-text-secondary); }
.cycle-review-relation__message--error { color: var(--performance-field-error-color); }
</style>
