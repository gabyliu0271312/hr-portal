<template>
  <PerformanceSurfaceCard variant="workbench" class="side-card announcement-card">
    <h2>公告</h2>
    <div v-if="loading" class="announcement-state" role="status">正在加载公告...</div>
    <div v-else-if="error" class="announcement-state" role="alert">
      {{ error }} <UiButton variant="text" @click="$emit('retry')">重试</UiButton>
    </div>
    <template v-else-if="items.length">
      <a v-for="item in items" :key="item.id" class="announcement-link" :href="item.link"
        :target="isExternal(item.link) ? '_blank' : undefined" :rel="isExternal(item.link) ? 'noreferrer' : undefined"
        @mouseenter="showTitle($event, item.title)" @focus="showTitle($event, item.title)"
        @mouseleave="anchor = null" @blur="anchor = null">
        <span>{{ item.title }}</span>
        <small v-if="item.require_ack && item.acknowledged" class="announcement-ack-status">已知悉</small>
        <time :datetime="item.updated_at">{{ formatTime(item.updated_at) }}</time>
      </a>
    </template>
    <div v-else class="announcement-state">暂无公告</div>
    <PerformancePopover :visible="Boolean(anchor)" :anchor="anchor" width="auto" @close="anchor = null">{{ title }}</PerformancePopover>
  </PerformanceSurfaceCard>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import type { PerformanceWorkbenchAnnouncementFeedItem } from '@/api/performance'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceSurfaceCard from './PerformanceSurfaceCard.vue'
import PerformancePopover from './PerformancePopover.vue'

const props = defineProps<{ items: PerformanceWorkbenchAnnouncementFeedItem[]; loading: boolean; error: string }>()
defineEmits<{ retry: [] }>()
const anchor = ref<HTMLElement | null>(null)
const title = ref('')
watch(() => props.items, () => { anchor.value = null })

function showTitle(event: Event, text: string) {
  anchor.value = event.currentTarget as HTMLElement
  title.value = text
}

function isExternal(link: string) { return /^(https?:|mailto:)/i.test(link) }

function formatTime(value: string) {
  const updatedAt = new Date(value).getTime()
  if (Number.isNaN(updatedAt)) return ''
  const days = Math.max(0, Math.floor((Date.now() - updatedAt) / 86_400_000))
  if (days === 0) return '今天'
  if (days < 30) return `${days} 天前`
  if (days < 365) return `${Math.floor(days / 30)} 个月前`
  return `${Math.floor(days / 365)} 年前`
}
</script>

<style scoped>
.announcement-card { gap: var(--spacing-3); }
.announcement-card h2 { margin: 0; color: var(--color-text-primary); font-size: var(--performance-page-title-size); font-weight: var(--font-weight-medium); line-height: var(--line-height-base); }
.announcement-link { display: flex; align-items: center; gap: var(--spacing-1); color: var(--color-text-primary); text-decoration: none; }
.announcement-link > span { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.announcement-link:hover > span { color: var(--color-action-primary-hover); }
.announcement-link:focus-visible { outline: 0; box-shadow: var(--performance-button-focus-ring); }
.announcement-link time { color: var(--color-text-placeholder); white-space: nowrap; }
.announcement-ack-status { flex-shrink: 0; margin-inline: var(--spacing-2); color: var(--color-text-secondary); font-size: var(--font-size-sm); }
.announcement-state { color: var(--color-text-placeholder); }
</style>
