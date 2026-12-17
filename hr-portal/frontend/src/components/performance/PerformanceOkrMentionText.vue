<template>
  <span>
    <template v-if="taskId && parts?.length">
      <template v-for="(part, index) in parts" :key="index"><UiButton
        v-if="part.open_id"
        variant="link"
        class="okr-mention"
        aria-haspopup="dialog"
        :aria-expanded="opened?.index === index"
        @click="toggle($event, index, part.open_id)"
      >{{ part.text }}</UiButton><template v-else>{{ part.text }}</template></template>
    </template><template v-else>{{ content }}</template>
  </span>
  <PerformancePopover
    v-if="opened"
    :visible="true"
    :anchor="opened.anchor"
    role="dialog"
    aria-label="飞书成员名片"
    align="start"
    side="prefer-bottom"
    close-on-outside
    @close="close"
  >
    <div v-if="status === 'loading'" role="status">正在加载飞书名片…</div>
    <div v-else-if="status === 'auth'" class="okr-profile-actions">
      <UiButton variant="link" :href="authorizeUrl" target="_blank" rel="noopener noreferrer" class="okr-mention">授权飞书成员名片</UiButton>
      <UiButton variant="link" class="okr-mention" @click="load(false)">授权完成，重试</UiButton>
    </div>
    <div v-else-if="status === 'error'" class="okr-profile-actions" role="alert">
      <span>暂时无法打开飞书名片。</span>
      <UiButton variant="link" class="okr-mention" @click="load(true)">重新授权</UiButton>
    </div>
    <div ref="mountPoint" />
  </PerformancePopover>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { performanceOkrApi, type PerformanceOkrTextPart } from '@/api/performance'
import { employeeSwitchEpoch } from '@/stores/identitySwitch'
import UiButton from '../ui/UiButton.vue'
import PerformancePopover from './PerformancePopover.vue'
import { configureOkrProfile, watchOkrProfileError } from './feishuOkrProfile'

const props = defineProps<{ content: string; parts?: PerformanceOkrTextPart[] | null; taskId?: number | string }>()
const opened = shallowRef<{ index: number; anchor: HTMLElement; openId: string }>()
const status = ref<'loading' | 'auth' | 'ready' | 'error'>('loading')
const authorizeUrl = ref('')
const mountPoint = ref<HTMLElement>()
let request = 0
let unmount: (() => void) | undefined
let unsubscribe: (() => void) | undefined
let resize: ResizeObserver | undefined
let timer: number | undefined

function dispose() {
  window.clearTimeout(timer)
  resize?.disconnect()
  unsubscribe?.()
  unmount?.()
  resize = undefined
  unsubscribe = undefined
  unmount = undefined
}

function close() {
  request++
  dispose()
  opened.value = undefined
}

async function load(reauthorize: boolean) {
  const selected = opened.value
  if (!selected || !props.taskId) return
  const current = ++request
  const isCurrent = () => request === current
  dispose()
  status.value = 'loading'
  const failed = () => {
    if (!isCurrent()) return
    request++
    dispose()
    status.value = 'error'
  }
  try {
    const data = await performanceOkrApi.profile(props.taskId, window.location.origin + window.location.pathname, reauthorize)
    if (!isCurrent()) return
    if ('authorize_url' in data) {
      authorizeUrl.value = data.authorize_url
      status.value = 'auth'
      return
    }
    const sdk = await configureOkrProfile(data.config, isCurrent)
    await nextTick()
    if (!isCurrent() || !mountPoint.value) return
    const mount = mountPoint.value
    unsubscribe = watchOkrProfileError(failed)
    const card = sdk.render('UserProfile', { openId: selected.openId }, mount)
    if (!isCurrent()) { card.unmount(); return }
    unmount = () => card.unmount()
    const check = () => {
      if (!isCurrent() || mount.getBoundingClientRect().height <= 0) return
      window.clearTimeout(timer)
      resize?.disconnect()
      status.value = 'ready'
    }
    if (typeof ResizeObserver !== 'undefined') {
      resize = new ResizeObserver(check)
      resize.observe(mount)
    }
    timer = window.setTimeout(() => { check(); if (status.value === 'loading') failed() }, 8000)
    check()
  } catch {
    failed()
  }
}

function toggle(event: MouseEvent, index: number, openId: string) {
  if (opened.value?.index === index) { close(); return }
  if (!(event.currentTarget instanceof HTMLElement)) return
  opened.value = { index, anchor: event.currentTarget, openId }
  void load(false)
}

watch(() => [props.taskId, props.parts, employeeSwitchEpoch.value], close)
onBeforeUnmount(close)
</script>

<style scoped>
.okr-mention.performance-button { height: auto; color: var(--performance-count-link-color); font: inherit; text-align: inherit; }
.okr-mention:hover { text-decoration: underline; }
.okr-profile-actions { display: flex; flex-wrap: wrap; gap: var(--spacing-3); }
</style>
