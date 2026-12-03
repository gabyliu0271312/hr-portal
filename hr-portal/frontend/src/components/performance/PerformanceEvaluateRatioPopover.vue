<template>
  <span ref="anchor" class="evaluate-ratio-anchor" :class="{ 'evaluate-ratio-anchor--manager': managerReview }" :aria-label="`360° 评估率 ${completion}`" @mouseenter="open" @mouseleave="scheduleClose" @focusin="open" @focusout="close">
    <span class="evaluate-ratio-text">{{ completion }}</span>
    <PerformancePopover :visible="visible" :anchor="anchor" name="evaluate-ratio-popover" width="var(--performance-evaluate-ratio-width)" :side="managerReview ? 'left' : 'auto'" :role="managerReview ? 'dialog' : 'tooltip'" :aria-label="managerReview ? '邀请和评估情况' : undefined" content-class="evaluate-ratio-popover__content" @close="close" @mouseenter="keepOpen" @mouseleave="scheduleClose">
      <template #default>
        <div class="evaluate-ratio-title-row" :class="{ 'evaluate-ratio-title-row--manager': managerReview }">
          <div class="evaluate-ratio-title-copy">
            <span class="evaluate-ratio-title-bar" aria-hidden="true"></span>
            <span class="evaluate-ratio-title">邀请和评估情况</span>
          </div>
          <UiButton v-if="managerReview" class="evaluate-ratio-manage" variant="text" aria-haspopup="dialog" @click.stop="openManagement">
            <svg class="evaluate-ratio-manage-icon" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M15.5 6.5a5 5 0 1 0-10.002.002A5 5 0 0 0 15.5 6.5Zm-5 3a3.001 3.001 0 0 1 0-6 3.001 3.001 0 0 1 0 6ZM4 19c0-.346.045-.68.125-1 .445-1.725 2.01-3 3.875-3h3.025a.5.5 0 0 0 .5-.5v-1a.5.5 0 0 0-.5-.5H8a6 6 0 0 0-6 6v2c0 .552.45 1 1 1h8.025a.5.5 0 0 0 .5-.5v-1a.5.5 0 0 0-.5-.5H4v-1Zm10.011 1.669a5.254 5.254 0 0 1-1.071-2.039l.646-.889a1.08 1.08 0 0 0 0-1.274L13 15.662a5.259 5.259 0 0 1 1.253-2.096l.928.101a1.083 1.083 0 0 0 1.11-.642l.378-.863a5.163 5.163 0 0 1 2.435-.034l.393.897a1.082 1.082 0 0 0 1.11.643l1.042-.114a5.258 5.258 0 0 1 1.226 1.989l-.672.924a1.083 1.083 0 0 0 0 1.274l.736 1.014a5.254 5.254 0 0 1-1.047 1.927l-1.285-.141a1.083 1.083 0 0 0-1.11.642l-.534 1.219c-.711.14-1.444.13-2.15-.03l-.522-1.189a1.082 1.082 0 0 0-1.11-.642l-1.17.128Zm3.928-1.319a2.1 2.1 0 1 0 0-4.2 2.1 2.1 0 0 0 0 4.2Z" fill="currentColor" /></svg>
            管理评估人
          </UiButton>
        </div>

        <div v-if="hasInvites" class="evaluate-ratio-list">
          <div v-if="evaluated.length" class="evaluate-ratio-group">
            <div class="evaluate-ratio-group-head">
              <span class="evaluate-ratio-group-label">已评估：{{ evaluated.length }}</span>
            </div>
            <div class="evaluate-ratio-people">
              <PerformanceMemberIdentity v-for="person in evaluated" :key="`e-${person.name}`" v-bind="personAvatarProps(person)" :display-name="person.name" size="sm" tag :dimission="person.dimission" />
            </div>
          </div>
          <div v-if="pending.length" class="evaluate-ratio-group">
            <div class="evaluate-ratio-group-head">
              <span class="evaluate-ratio-group-label">未评估：{{ pending.length }}</span>
              <span v-if="canRemindVisible" class="evaluate-ratio-remind">
                <PerformanceReminderButton variant="text" :aria-label="`催办 ${pending.length} 名未评估人`" @click="remind" />
              </span>
            </div>
            <div class="evaluate-ratio-people">
              <PerformanceMemberIdentity v-for="person in pending" :key="`p-${person.name}`" v-bind="personAvatarProps(person)" :display-name="person.name" size="sm" tag :dimission="person.dimission" />
            </div>
          </div>
        </div>
        <div v-else class="evaluate-ratio-empty">暂未邀请360°评估人</div>

        <div v-if="dimissionCount > 0" class="evaluate-ratio-dimission">有 {{ dimissionCount }} 名已离职或账号暂停使用的成员：</div>
      </template>
    </PerformancePopover>
  </span>
</template>

<script setup lang="ts">
import { personAvatarProps } from '@/components/ui/personAvatar'
import { computed, ref } from 'vue'
import type { PerformanceEvaluateRatio } from '@/api/performance'
import UiButton from '../ui/UiButton.vue'
import PerformancePopover from './PerformancePopover.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformanceReminderButton from './PerformanceReminderButton.vue'

const props = withDefaults(defineProps<{
  completion: string
  ratio?: PerformanceEvaluateRatio | null
  canRemind?: boolean
  managerReview?: boolean
}>(), { ratio: null, canRemind: false })
const emit = defineEmits<{ remind: [count: number]; manage: [] }>()

const anchor = ref<HTMLElement | null>(null)
const visible = ref(false)
let closeTimer: ReturnType<typeof setTimeout> | null = null

const hasInvites = computed(() => Boolean(props.ratio && (props.ratio.evaluated.length || props.ratio.pending.length)))
const evaluated = computed(() => props.ratio?.evaluated || [])
const pending = computed(() => props.ratio?.pending || [])
const dimissionCount = computed(() => props.ratio?.dimission_count || 0)
const canRemindVisible = computed(() => Boolean(props.ratio && props.ratio.invite_stage === 'in_progress' && props.canRemind))

function keepOpen() { if (closeTimer !== null) clearTimeout(closeTimer); closeTimer = null }
function open() {
  keepOpen()
  visible.value = true
}
function scheduleClose() {
  keepOpen()
  if (visible.value) closeTimer = setTimeout(close, 120)
}
function close() {
  keepOpen()
  visible.value = false
}
function openManagement() {
  close()
  emit('manage')
}
function remind() { emit('remind', pending.value.length) }
</script>

<style scoped>
.evaluate-ratio-anchor { display: inline-block; cursor: default; }
.evaluate-ratio-anchor--manager { cursor: pointer; }
.evaluate-ratio-text { color: var(--color-primary); }
.evaluate-ratio-title-row { display: flex; align-items: center; margin-bottom: var(--spacing-25); }
.evaluate-ratio-title-row--manager { flex-wrap: wrap; justify-content: space-between; gap: var(--spacing-2); margin-bottom: var(--spacing-5); }
.evaluate-ratio-title-copy { display: flex; align-items: center; }
.evaluate-ratio-title-bar { display: inline-block; width: var(--spacing-1); height: var(--spacing-4); margin: var(--spacing-1) var(--spacing-2) var(--spacing-1) 0; border-radius: var(--radius-xs); background: var(--color-primary); flex: none; }
.evaluate-ratio-title-row--manager .evaluate-ratio-title-bar { width: var(--performance-evaluate-ratio-accent-width); border-radius: 0; }
.evaluate-ratio-title { color: var(--color-text-primary); font-size: var(--font-size-lg); font-weight: var(--font-weight-semibold); line-height: var(--performance-header-title-line-height); }
.evaluate-ratio-manage.performance-button { flex: none; height: auto; margin-left: auto; padding: var(--performance-evaluate-ratio-action-padding-y) var(--spacing-1); border: 0; }
.evaluate-ratio-manage :deep(.performance-button__content) { gap: var(--spacing-1); }
.evaluate-ratio-manage-icon { width: var(--performance-evaluate-ratio-action-icon-size); height: var(--performance-evaluate-ratio-action-icon-size); }
.evaluate-ratio-list { display: flex; flex-direction: column; }
.evaluate-ratio-group { padding: var(--spacing-3); margin-bottom: var(--performance-evaluate-ratio-group-gap); border-radius: var(--radius-md); background: var(--perf-n-50); }
.evaluate-ratio-group:last-child { margin-bottom: 0; }
.evaluate-ratio-group-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: var(--spacing-2); line-height: var(--performance-popover-line-height); }
.evaluate-ratio-group-label { color: var(--color-text-primary); font-size: var(--font-size-md); font-weight: var(--font-weight-semibold); }
.evaluate-ratio-people { display: flex; flex-wrap: wrap; gap: var(--spacing-4) var(--spacing-2); }
.evaluate-ratio-people :deep(.member-name) { font-size: var(--font-size-md); line-height: var(--performance-popover-line-height); }
.evaluate-ratio-empty { color: var(--color-text-secondary); font-size: var(--font-size-md); line-height: var(--performance-popover-line-height); }
.evaluate-ratio-dimission { padding-top: var(--spacing-3); color: var(--color-text-secondary); font-size: var(--font-size-md); line-height: var(--performance-popover-line-height); }
.evaluate-ratio-remind { margin-left: var(--spacing-3); }
</style>
