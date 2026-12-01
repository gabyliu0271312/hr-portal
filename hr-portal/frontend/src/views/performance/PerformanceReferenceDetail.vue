<template>
  <PerformanceTaskWorkspace>
    <div class="reference-detail">
      <UiSurface v-if="detail" radius="all" min-width="0" class="reference-detail__headline">
        <header>
          <p class="reference-detail__cycle">{{ detail.cycle_name }}</p>
          <h1>{{ detail.person.display_name }}</h1>
          <div v-if="detail.person.profile_fields.length" class="reference-detail__profile">
            <template v-for="(field, index) in detail.person.profile_fields" :key="field.key">
              <PerformanceProfileSeparator v-if="index" />
              <span>{{ field.key === 'direct_supervisor' ? `${field.label}：` : '' }}{{ field.value }}{{ field.key === 'hire_date' ? ' 入职' : '' }}</span>
            </template>
          </div>
        </header>
      </UiSurface>
      <PerformanceLineTabs v-if="detail" class="reference-detail__tabs" :model-value="detail.active_tab" :tabs="detail.tabs" sticky flush @update:model-value="selectTab">
        <div class="reference-detail__body">
          <UiSurface v-if="loading" radius="all" min-width="0" role="status">正在加载绩效详情…</UiSurface>
          <PerformanceReferenceDetailHistory v-else-if="detail.section.kind === 'more_reference'" :title="detail.section.title" :task-id="taskId" :records="detail.section.records" />
          <UiSurface v-else radius="all" min-width="0">
            <PerformanceReferenceContent :key="detail.section.tab.key" :reference="detail.section.tab" show-title />
          </UiSurface>
        </div>
      </PerformanceLineTabs>
      <UiSurface v-else radius="all" min-width="0">
        <div v-if="loading" role="status">正在加载绩效详情…</div>
        <div v-else-if="error" role="alert">{{ error }} <UiButton v-if="retry" variant="link" @click="load()">重试</UiButton></div>
      </UiSurface>
    </div>
  </PerformanceTaskWorkspace>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getPerformanceReferenceDetail, type PerformanceReferenceDetail } from '@/api/performanceReferenceDetail'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import UiButton from '@/components/ui/UiButton.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import PerformanceLineTabs from '@/components/performance/PerformanceLineTabs.vue'
import PerformanceProfileSeparator from '@/components/performance/PerformanceProfileSeparator.vue'
import PerformanceReferenceContent from '@/components/performance/PerformanceReferenceContent.vue'
import PerformanceReferenceDetailHistory from '@/components/performance/PerformanceReferenceDetailHistory.vue'
import PerformanceTaskWorkspace from '@/components/performance/PerformanceTaskWorkspace.vue'

const route = useRoute()
const router = useRouter()
const routeString = (value: unknown) => typeof value === 'string' ? value : ''
const taskId = computed(() => routeString(route.query.task_id))
const openingId = computed(() => routeString(route.query.opening_id))
const tab = computed(() => routeString(route.query.tab))
const detail = ref<PerformanceReferenceDetail | null>(null)
const loading = ref(true)
const error = ref('')
const retry = ref(false)
let scope = ''
let request = 0

async function load() {
  const current = ++request
  const nextScope = `${employeeSwitchEpoch.value}:${taskId.value}:${openingId.value}`
  if (scope !== nextScope) detail.value = null
  scope = nextScope
  error.value = ''
  retry.value = false
  if (![taskId.value, openingId.value].every(value => /^[1-9]\d{0,18}$/.test(value))) {
    loading.value = false
    error.value = '该绩效详情不可查看'
    return
  }
  loading.value = true
  try {
    const result = await getPerformanceReferenceDetail(taskId.value, openingId.value, tab.value || undefined)
    if (current === request) detail.value = result
  } catch (response) {
    if (current !== request) return
    detail.value = null
    const status = (response as { response?: { status?: number } })?.response?.status
    retry.value = status !== 403 && status !== 404 && status !== 422
    error.value = retry.value ? '绩效详情加载失败' : '该绩效详情不可查看'
  } finally {
    if (current === request) loading.value = false
  }
}

function selectTab(key: string) {
  void router.replace({ query: { ...route.query, tab: key } })
}
function onPageShow(event: PageTransitionEvent) {
  if (event.persisted) {
    detail.value = null
    void load()
  }
}
watch([taskId, openingId, tab, employeeSwitchEpoch], load, { immediate: true, flush: 'sync' })
onMounted(() => window.addEventListener('pageshow', onPageShow))
onBeforeUnmount(() => {
  ++request
  window.removeEventListener('pageshow', onPageShow)
})
</script>

<style scoped>
.reference-detail { width: 100%; max-width: var(--performance-review-content-max-width); margin-inline: auto; }
.reference-detail__headline { margin-bottom: var(--spacing-2); }
.reference-detail__cycle { margin: 0 0 var(--spacing-1); color: var(--color-text-secondary); }
.reference-detail h1 { margin: 0; font-size: var(--performance-header-title-size); line-height: var(--performance-header-title-line-height); }
.reference-detail__profile { display: flex; flex-wrap: wrap; align-items: center; margin-top: var(--spacing-1); color: var(--color-text-secondary); }
.reference-detail__tabs :deep(.line-tabs-holder) { top: 0; background: var(--color-bg-card); }
.reference-detail__tabs :deep(.line-tabs-overflow) { overflow: auto hidden; }
.reference-detail__tabs :deep(.line-tabs-item) { flex-shrink: 0; }
.reference-detail__body { padding-top: var(--spacing-2); background: var(--performance-review-page-bg); }
</style>
