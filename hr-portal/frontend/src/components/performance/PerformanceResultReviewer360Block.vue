<template>
  <section v-if="visibleContents.length || visibility === 'hidden'" class="pr360-block" :aria-label="title">
    <div class="pr360-head">
      <h3 class="pr360-title">{{ title }}</h3>
      <UiButton v-if="visibleContents.length" variant="text" size="small" class="pr360-toggle" :aria-expanded="allExpanded" @click="toggleAll">
        {{ allExpanded ? '收起详情' : '展开详情' }}
      </UiButton>
    </div>
    <PerformancePromptNotice v-if="visibility === 'hidden' || detailMode === 'voluntary_only'" type="warning" multiline>{{ visibility === 'hidden' ? '已提交评价人数未达到匿名下限，暂不可查看评价详情。' : '已提交评价人数未达到匿名下限，当前仅展示自愿评价内容。' }}</PerformancePromptNotice>
    <div v-for="content in visibleContents" :key="contentKey(content)" class="pr360-reviewer">
      <div class="pr360-comment">
        <button type="button" class="pr360-comment__toggle" :aria-expanded="isExpanded(contentKey(content))" :aria-label="`${isExpanded(contentKey(content)) ? '收起' : '展开'}${reviewerName(content)}的反馈`" @click="toggleReviewer(contentKey(content))">
          <svg v-if="isExpanded(contentKey(content))" width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M11.22 18.46a1 1 0 0 0 1.56 0l8.305-10.334a1 1 0 0 0-.78-1.626H3.696a1 1 0 0 0-.78 1.626L11.22 18.46Z" fill="currentColor"/></svg>
          <svg v-else width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M18.627 11.22a1 1 0 0 1 0 1.56L8.291 21.084a1 1 0 0 1-1.626-.78V3.696a1 1 0 0 1 1.626-.78l10.335 8.305Z" fill="currentColor"/></svg>
        </button>
        <PerformanceMemberIdentity v-bind="personAvatarProps(visibility === 'anonymous' || visibility === 'hidden' ? null : content.reviewer)" :display-name="reviewerName(content)" size="sm" />
      </div>
      <div v-if="isExpanded(contentKey(content))" class="pr360-items">
        <div v-for="section in content.form_schema" :key="section.id" class="pr360-section">
          <div v-if="(!section.hide_name && section.name) || section.description" class="pr360-section__header">
            <div v-if="!section.hide_name && section.name" class="pr360-section__title">{{ section.name }}</div>
            <div v-if="section.description" class="pr360-section__description">{{ section.description }}</div>
          </div>
          <PerformanceTemplateRenderer mode="readonly" :show-header="false" :sections="[section]" :answers="content.answers" />
        </div>
      </div>
    </div>
  </section>
</template>

<script lang="ts">
import type { PerformanceResultContent } from '@/api/performance'

export function hasVisibleReviewer360Content(content: PerformanceResultContent) {
  function hasText(value: unknown): boolean {
    if (Array.isArray(value)) return value.some(hasText)
    if (value == null) return false
    const element = document.createElement('div')
    element.innerHTML = String(value)
    element.querySelectorAll('script,style,iframe,object,embed').forEach(node => node.remove())
    return Boolean(element.textContent?.replace(/[\s​﻿]/g, ''))
  }
  return content.form_schema.some(section => (section.elements ?? section.fields.map(field => ({ kind: 'field' as const, id: field.id }))).some(element => {
    if (element.kind === 'prompt') return element.prompt.allowView !== false && !element.prompt.onlyWhenFilling && (hasText(element.prompt.title) || hasText(element.prompt.content))
    const field = section.fields.find(field => field.id === element.id)
    if (!field) return false
    const value = content.answers[field.id]
    if (field.type === 'rating' || field.type === 'single_select') {
      return (Array.isArray(value) ? value : [value]).some(item => field.allow_unknown && item === '__unknown__' || field.options?.some(option => option.id === String(item)))
    }
    if (field.type === 'tag_with_followup') {
      return (Array.isArray(value) ? value : [value]).some(item => {
        const tags = typeof item === 'string' ? [item] : item?.tags
        return Array.isArray(tags) && tags.some(tag => field.options?.some(option => option.id === String(tag)))
      })
    }
    return hasText(value)
  }))
}
</script>

<script setup lang="ts">
import { personAvatarProps } from '@/components/ui/personAvatar'
import { computed, ref, watch } from 'vue'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformanceTemplateRenderer from './PerformanceTemplateRenderer.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'

const props = withDefaults(defineProps<{
  title?: string
  contents?: PerformanceResultContent[]
  visibility?: 'named' | 'anonymous' | 'hidden'
  detailMode?: 'all' | 'voluntary_only' | 'hidden'
}>(), { title: '360°反馈（自愿评估）', contents: () => [] })

const expandedIds = ref<string[]>([])
const visibleContents = computed(() => props.contents.filter(hasVisibleReviewer360Content))
const allExpanded = computed(() => visibleContents.value.length > 0 && visibleContents.value.every(content => isExpanded(contentKey(content))))
function contentKey(content: PerformanceResultContent) { return content.display_key || String(content.task_id) }
function reviewerName(content: PerformanceResultContent) { return content.reviewer?.display_name || content.reviewer?.employee_no || '评估人' }
function isExpanded(id: string) { return expandedIds.value.includes(id) }
function toggleReviewer(id: string) { expandedIds.value = isExpanded(id) ? expandedIds.value.filter(value => value !== id) : [...expandedIds.value, id] }
function toggleAll() { expandedIds.value = allExpanded.value ? [] : visibleContents.value.map(content => contentKey(content)) }
watch(() => props.contents, () => { expandedIds.value = [] })
</script>

<style scoped>
.pr360-block{min-width:0;color:var(--color-text-primary);font:400 var(--font-size-md)/22px var(--font-sans)}
.pr360-head{display:flex;align-items:center;justify-content:space-between;gap:var(--spacing-3);padding:var(--spacing-3) 0}
.pr360-title{min-width:0;margin:0;font-size:20px;font-weight:600;line-height:30px;overflow-wrap:anywhere}
.pr360-toggle{flex:none}
.pr360-reviewer + .pr360-reviewer{margin-top:var(--spacing-2)}
.pr360-comment{display:flex;align-items:center;gap:var(--spacing-2);min-height:48px;padding:var(--spacing-2);box-sizing:border-box}
.pr360-comment__toggle{display:grid;place-items:center;flex:none;width:20px;height:20px;padding:0;border:0;border-radius:var(--radius-md);background:transparent;color:var(--color-text-secondary);cursor:pointer}
.pr360-comment__toggle:hover{background:var(--performance-icon-button-hover-background)}
.pr360-comment__toggle:focus-visible{outline:0;box-shadow:var(--performance-button-focus-ring)}
.pr360-items{box-sizing:border-box;padding:var(--spacing-4);border-radius:var(--radius-sm);background:var(--performance-review-readonly-surface)}
.pr360-section + .pr360-section{margin-top:var(--spacing-4)}
.pr360-section__header{margin-bottom:var(--spacing-3)}
.pr360-section__title{font-weight:600;line-height:24px}
.pr360-section__description{color:var(--color-text-secondary);white-space:pre-wrap;overflow-wrap:anywhere}
.pr360-empty{margin:var(--spacing-2) 0;color:var(--color-text-secondary)}
</style>
