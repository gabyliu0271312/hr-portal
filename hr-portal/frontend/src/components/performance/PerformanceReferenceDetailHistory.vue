<template>
  <UiSurface class="history-reference" radius="all" min-width="0" padding="var(--spacing-4) var(--spacing-5)">
    <h2>{{ title }}</h2>
    <slot v-if="!rows.length" name="empty">
      <p class="history-reference__empty">暂无可查看的绩效记录</p>
    </slot>
    <div v-else class="history-reference__records">
      <article v-for="record in rows" :key="record.key" class="history-record" :class="{ 'history-record--ongoing': record.status_label === '进行中' }">
        <header class="history-record__header" :class="{ 'history-record__header--active': record.status_label }">
          <time :datetime="date(record.end_at || record.start_at)">{{ date(record.end_at || record.start_at) }}</time>
          <span class="history-record__cycle" :title="record.cycle_name">{{ record.cycle_name }}</span>
          <span v-if="record.status_label" class="history-record__status">{{ record.status_label }}</span>
          <div v-if="record.location" class="history-record__actions">
            <UiButton v-if="employeeSwitchSession" variant="link" class="history-record__detail" :aria-label="`${record.cycle_name}详情`" @click="openDetail(record.location)">详情</UiButton>
            <RouterLink v-else class="history-record__detail" :to="detailLink(record.location)" target="_blank" rel="noopener" :aria-label="`${record.cycle_name}详情（新标签页）`"
              @click.prevent="openDetail(record.location)" @auxclick.middle.prevent="openDetail(record.location)">详情</RouterLink>
          </div>
        </header>
        <div class="history-record__body">
          <span class="history-record__label">绩效：</span>
          <span v-if="!record.ratings.length" class="history-record__label">--</span>
          <dl v-else class="history-record__ratings">
            <div v-for="(rating, index) in record.ratings" :key="index">
              <dt>{{ rating.name }}</dt>
              <dd><PerformanceRatingTag :label="rating.code || rating.value" :title="rating.value" :color="rating.color" compact /></dd>
            </div>
          </dl>
        </div>
      </article>
    </div>
  </UiSurface>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRouter, type RouteLocationRaw } from 'vue-router'
import { employeeSwitchSession } from '@/stores/identitySwitch'
import { hasTabSession, performanceEntry } from '@/utils/performanceFeishu'
import { openPerformanceTab } from '@/utils/performanceSettingsNavigation'
import UiButton from '@/components/ui/UiButton.vue'
import type { PerformanceOngoingReferenceRecord, PerformanceReferenceRecord } from '@/api/performance'
import { performanceReferenceDetailLocation, performanceReferenceReadLocation, type PerformanceReferenceSource } from '@/api/performanceReferenceDetail'
import UiSurface from '@/components/ui/UiSurface.vue'
import PerformanceRatingTag from './PerformanceRatingTag.vue'

const router = useRouter()
function detailLink(location: RouteLocationRaw) {
  return hasTabSession() ? { path: performanceEntry, query: { redirect: router.resolve(location).fullPath } } : location
}
function openDetail(location: RouteLocationRaw | null) {
  if (!location) return
  if (employeeSwitchSession.value) return void router.push(location)
  openPerformanceTab(router.resolve(location).fullPath)
}

const props = defineProps<{ title: string; source: PerformanceReferenceSource; records: PerformanceReferenceRecord[]; ongoingRecords?: PerformanceOngoingReferenceRecord[] }>()
const rows = computed(() => [
  ...(props.ongoingRecords ?? []).map(record => ({
    ...record, ratings: [], location: record.read_task_id ? performanceReferenceReadLocation(record.read_task_id)
      : typeof props.source === 'object' ? performanceReferenceDetailLocation(props.source, 'ongoing') : null,
  })),
  ...props.records.map(record => ({
    ...record, key: `opening:${record.opening_id}`, location: performanceReferenceDetailLocation(props.source, record.opening_id),
  })),
])
const formatter = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' })
const date = (value: string) => value ? formatter.format(new Date(value)) : ''
</script>

<style scoped>
.history-reference { flex: 1 0 auto; min-width: 0; box-sizing: border-box; color: var(--color-text-primary); font-size: var(--font-size-md); line-height: var(--performance-settings-help-line-height); overflow-wrap: anywhere; }
.history-reference h2 { margin: 0; font-size: var(--font-size-lg); line-height: var(--performance-header-title-line-height); font-weight: var(--font-weight-semibold); }
.history-reference :deep(.history-reference__empty) { margin: var(--spacing-3) 0 0; color: var(--performance-text-secondary); }
.history-reference__records { display: flex; flex-direction: column; gap: var(--spacing-3); margin-block: var(--spacing-3); }
.history-record { overflow: hidden; border: var(--ui-control-border-width) solid var(--perf-n-300); border-radius: var(--radius-lg); padding-bottom: var(--spacing-3); }
.history-record__header { display: flex; align-items: center; padding: var(--performance-reference-record-padding); margin-bottom: var(--spacing-1); }
.history-record__header--active { padding-bottom: var(--performance-reference-record-header-inset); background: var(--performance-prompt-info-background); }
.history-record__header time { flex: none; margin-inline-end: var(--spacing-2); font-weight: var(--font-weight-semibold); line-height: var(--performance-button-line-height); }
.history-record__cycle { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--performance-text-secondary); line-height: var(--performance-button-line-height); }
.history-record__status { flex: none; margin-inline-start: var(--spacing-2); padding-inline: var(--ui-tag-padding-x); border-radius: var(--radius-sm); background: var(--performance-button-text-active-background); color: var(--color-primary-hover); font-size: var(--font-size-xs); line-height: var(--spacing-5); }
.history-record__actions { flex: none; margin-inline-start: auto; }
.history-record__detail { margin-inline-start: var(--spacing-6); color: var(--color-primary); text-decoration: none; white-space: nowrap; }
.history-record__body { display: flex; align-items: flex-start; column-gap: var(--spacing-1); padding-inline: var(--spacing-4); }
.history-record__label { flex: none; margin-top: var(--spacing-2); color: var(--performance-text-secondary); }
.history-record__ratings { display: flex; flex-wrap: wrap; column-gap: var(--spacing-6); min-width: 0; margin: 0; }
.history-record__ratings > div { display: flex; align-items: flex-start; gap: var(--spacing-2); max-width: 100%; margin-top: var(--spacing-2); }
.history-record__ratings dd { display: flex; align-items: flex-start; min-width: min(var(--spacing-8), 100%); margin: 0; }
</style>
