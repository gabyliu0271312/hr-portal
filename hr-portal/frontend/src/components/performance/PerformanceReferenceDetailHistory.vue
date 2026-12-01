<template>
  <UiSurface class="reference-history" radius="all" min-width="0">
    <PerformanceAssessmentPreviewHeader :name="title" heading-tag="h2" />
    <p v-if="!records.length" class="reference-history__empty">暂无历史绩效信息</p>
    <article v-for="record in records" :key="record.opening_id" class="reference-history__record">
      <header class="reference-history__heading" :class="{ 'reference-history__heading--active': record.status_label }">
        <time :datetime="record.end_at">{{ date(record.end_at || record.start_at) }}</time>
        <strong>{{ record.cycle_name }}</strong>
        <span v-if="record.status_label" class="reference-history__status">{{ record.status_label }}</span>
        <RouterLink :to="performanceReferenceDetailLocation(taskId, record.opening_id)" target="_blank" rel="noopener" :aria-label="`${record.cycle_name}详情（新标签页）`">详情</RouterLink>
      </header>
      <div class="reference-history__body">
        <span>绩效：</span>
        <dl>
          <div v-for="(rating, index) in record.ratings" :key="index">
            <dt>{{ rating.name }}</dt>
            <dd>{{ rating.value }}</dd>
          </div>
        </dl>
      </div>
    </article>
  </UiSurface>
</template>

<script setup lang="ts">
import { performanceReferenceDetailLocation, type HistoricalPerformanceRecord } from '@/api/performanceReferenceDetail'
import UiSurface from '@/components/ui/UiSurface.vue'
import PerformanceAssessmentPreviewHeader from './PerformanceAssessmentPreviewHeader.vue'

defineProps<{ title: string; taskId: string; records: HistoricalPerformanceRecord[] }>()
const formatter = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' })
const date = (value: string) => value ? formatter.format(new Date(value)) : ''
</script>

<style scoped>
.reference-history__empty { margin: var(--spacing-4) 0 0; color: var(--color-text-secondary); }
.reference-history__record { margin-top: var(--spacing-4); overflow: hidden; border: var(--ui-control-border-width) solid var(--color-line-divider); border-radius: var(--radius-lg); }
.reference-history__heading { display: flex; flex-wrap: wrap; align-items: center; gap: var(--spacing-3); padding: var(--spacing-3) var(--spacing-4); background: var(--ui-page-background); overflow-wrap: anywhere; }
.reference-history__heading--active { background: var(--performance-prompt-info-background); }
.reference-history__heading a { margin-inline-start: auto; white-space: nowrap; color: var(--color-primary); }
.reference-history__status { background: var(--performance-prompt-info-background); color: var(--color-primary); border-radius: var(--radius-sm); padding-inline: var(--spacing-2); }
.reference-history__body { display: flex; gap: var(--spacing-2); padding: var(--spacing-3) var(--spacing-4); }
.reference-history__body > span { white-space: nowrap; }
.reference-history__body dl { margin: 0; min-width: 0; }
.reference-history__body dl > div { display: flex; flex-wrap: wrap; gap: var(--spacing-2); }
.reference-history__body dt { color: var(--color-text-secondary); }
.reference-history__body dd { margin: 0; overflow-wrap: anywhere; }
</style>
