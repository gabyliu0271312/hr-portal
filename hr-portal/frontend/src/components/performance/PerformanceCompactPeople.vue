<script setup lang="ts">
import { personAvatarProps, type PersonAvatarFields } from '@/components/ui/personAvatar'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import UiButton from '../ui/UiButton.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformancePopover from './PerformancePopover.vue'

const props = withDefaults(defineProps<{ people: Array<PersonAvatarFields & { employee_no?: string; display_name: string }>; variant?: 'names' | 'tags' }>(), { variant: 'names' })
const root = ref<HTMLElement>()
const probe = ref<HTMLElement>()
const button = ref<InstanceType<typeof UiButton> | null>(null)
const anchor = computed<HTMLButtonElement | null>(() => button.value?.$el ?? null)
const tags = computed(() => props.variant === 'tags')
const visibleCount = ref(tags.value ? 1 : 0)
const visible = computed(() => props.people.slice(0, visibleCount.value))
const remaining = computed(() => props.people.slice(visibleCount.value))
const probeCount = computed(() => String(Math.max(props.people.length - 1, 1)).replace(/\d/g, '9'))
const popoverId = useId()
const open = ref(false)
let timer: number | undefined
let observer: ResizeObserver | undefined

function measure() {
  if (!root.value || !probe.value) return
  const available = root.value.clientWidth
  if (!available && tags.value) return
  const widths = Array.from(probe.value.querySelectorAll('.compact-people__item, .compact-people__tag'), child => child.getBoundingClientRect().width)
  const gap = parseFloat(getComputedStyle(root.value).columnGap) || 0
  const overflowWidth = probe.value.querySelector('.compact-people__overflow')?.getBoundingClientRect().width || 0
  if (tags.value && widths.reduce((total, width) => total + width, 0) + Math.max(0, widths.length - 1) * gap <= available) {
    visibleCount.value = widths.length
    close()
    return
  }
  let used = 0
  let count = 0
  for (const width of widths) {
    const remaining = widths.length - count - 1
    const reserve = remaining ? (tags.value ? overflowWidth + gap : 18 + String(remaining).length * 8) : 0
    const nextWidth = used + width + (count ? gap : 0)
    if (nextWidth + reserve > available) break
    used = nextWidth
    count++
  }
  visibleCount.value = tags.value && widths.length ? Math.max(1, count) : count
}
function show() { window.clearTimeout(timer); open.value = true }
function close() { window.clearTimeout(timer); open.value = false }
function scheduleHide() {
  window.clearTimeout(timer)
  timer = window.setTimeout(() => { if (document.activeElement !== anchor.value) close() }, 120)
}
onMounted(() => {
  if (typeof ResizeObserver !== 'undefined' && root.value) {
    observer = new ResizeObserver(measure)
    observer.observe(root.value)
    if (probe.value) observer.observe(probe.value)
  }
  measure()
})
watch(() => [props.people, props.variant], () => { close(); void nextTick(measure) })
onBeforeUnmount(() => { observer?.disconnect(); close() })
</script>

<template>
  <div ref="root" class="compact-people" :class="{ 'compact-people--tags': tags }">
    <template v-if="tags">
      <span v-if="!people.length">--</span>
      <PerformanceMemberIdentity v-for="(person, index) in visible" :key="person.employee_no ?? index" class="compact-people__tag" v-bind="personAvatarProps(person)" :display-name="person.display_name" size="sm" tag />
      <UiButton v-if="remaining.length" ref="button" class="compact-people__overflow compact-people__overflow--tag" variant="link"
        :aria-label="`查看其余 ${remaining.length} 人`" :aria-describedby="open ? popoverId : undefined"
        @mouseenter="show" @mouseleave="scheduleHide" @focus="show" @blur="close" @click.stop="show" @mouseover.stop @mouseout.stop>+{{ remaining.length }}</UiButton>
      <PerformancePopover v-if="remaining.length" :id="popoverId" :visible="open" :anchor="anchor" width="auto" max-width="var(--performance-popover-width)" max-height="var(--performance-popover-max-height)"
        name="performance-compact-people-popover" close-on-outside @mouseenter="show" @mouseleave="scheduleHide" @close="close">
        <ul class="compact-people__remainder">
          <li v-for="(person, index) in remaining" :key="person.employee_no ?? index"><PerformanceMemberIdentity v-bind="personAvatarProps(person)" :display-name="person.display_name" size="sm" /></li>
        </ul>
      </PerformancePopover>
    </template>
    <template v-else>
      <span v-for="(person, index) in visible" :key="person.employee_no ?? index" class="compact-people__item" :title="person.display_name">
        <span class="compact-people__name">{{ person.display_name }}</span><span v-if="index < people.length - 1">,</span>
      </span>
      <span v-if="remaining.length" class="compact-people__overflow" :title="remaining.map(person => person.display_name).join('、')">+{{ remaining.length }}</span>
    </template>
    <div ref="probe" class="compact-people__probe" aria-hidden="true" inert>
      <template v-if="tags">
        <PerformanceMemberIdentity v-for="(person, index) in people" :key="person.employee_no ?? index" class="compact-people__tag" v-bind="personAvatarProps(person)" :display-name="person.display_name" size="sm" tag />
        <UiButton v-if="people.length > 1" class="compact-people__overflow compact-people__overflow--tag" variant="link" tabindex="-1">+{{ probeCount }}</UiButton>
      </template>
      <template v-else>
        <span v-for="(person, index) in people" :key="person.employee_no ?? index" class="compact-people__item"><span class="compact-people__name">{{ person.display_name }}</span><span v-if="index < people.length - 1">,</span></span>
      </template>
    </div>
  </div>
</template>

<style scoped>
.compact-people{position:relative;display:flex;align-items:center;width:100%;min-width:0;height:var(--performance-compact-people-height);overflow:hidden;margin-left:calc(-1 * var(--spacing-2))}
.compact-people__item{display:inline-flex;flex:0 0 auto;align-items:center;box-sizing:border-box;padding:var(--spacing-1) var(--spacing-2);line-height:var(--performance-popover-line-height);white-space:nowrap}
.compact-people__name{max-width:var(--performance-compact-people-name-width);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.compact-people__overflow{flex:0 0 auto;margin-left:var(--performance-popover-gap);color:var(--color-primary);white-space:nowrap}
.compact-people__probe{position:absolute;top:0;left:0;display:flex;gap:inherit;width:max-content;visibility:hidden;pointer-events:none}
.compact-people--tags{height:auto;gap:var(--spacing-1);margin-left:0}
.compact-people__tag{flex:0 1 auto;max-width:var(--performance-member-group-name-max-width)}
button.compact-people__overflow--tag.performance-button{height:var(--performance-authorization-count-height);margin-left:0;padding:0 var(--spacing-2);border-radius:var(--performance-authorization-count-radius);background:var(--performance-authorization-count-background);color:var(--color-text-primary);font-weight:var(--font-weight-normal)}
button.compact-people__overflow--tag.performance-button:hover,button.compact-people__overflow--tag.performance-button:focus-visible{background:var(--performance-authorization-count-hover-background)}
.compact-people__remainder{display:grid;gap:var(--spacing-1);margin:0;padding:0;list-style:none}
</style>
