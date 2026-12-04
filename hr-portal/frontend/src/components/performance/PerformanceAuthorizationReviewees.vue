<template>
  <span class="authorization-reviewees">
    <PerformanceMemberIdentity v-if="reviewees[0]" :display-name="reviewees[0]" v-bind="personAvatarProps(avatars?.[0])" record tag />
    <span v-else>--</span>
    <UiButton v-if="reviewees.length > 1" ref="button" class="authorization-reviewees__count" variant="link"
      :aria-label="`查看其余 ${reviewees.length - 1} 位被评估人`" :aria-describedby="open ? tooltipId : undefined"
      @mouseenter="show" @mouseleave="scheduleHide" @focus="show" @blur="close" @click="show" @mouseover.stop @mouseout.stop>
      +{{ reviewees.length - 1 }}
    </UiButton>
  </span>
  <PerformancePopover
    :id="tooltipId" :visible="open && reviewees.length > 1" :anchor="trigger" width="auto" max-height="var(--performance-popover-max-height)"
    name="authorization-reviewees-tooltip" close-on-outside @mouseenter="show" @mouseleave="scheduleHide" @close="close">
    <ul class="authorization-reviewees__list">
      <li v-for="(name, index) in reviewees" :key="index">{{ name }}</li>
    </ul>
  </PerformancePopover>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, useId, watch } from 'vue'
import UiButton from '@/components/ui/UiButton.vue'
import { personAvatarProps, type PersonAvatarFields } from '@/components/ui/personAvatar'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'
import PerformancePopover from './PerformancePopover.vue'

const props = defineProps<{ reviewees: string[]; avatars?: PersonAvatarFields[] }>()
const button = ref<InstanceType<typeof UiButton> | null>(null)
const trigger = computed<HTMLButtonElement | null>(() => button.value?.$el ?? null)
const open = ref(false)
const tooltipId = useId()
let timer: number | undefined
function show() { window.clearTimeout(timer); open.value = true }
function close() { window.clearTimeout(timer); open.value = false }
function scheduleHide() {
  window.clearTimeout(timer)
  timer = window.setTimeout(() => { if (document.activeElement !== trigger.value) close() }, 120)
}
watch(() => props.reviewees, close)
onBeforeUnmount(close)
</script>

<style scoped>
.authorization-reviewees { display:inline-flex; max-width:100%; align-items:center; gap:var(--spacing-2); vertical-align:middle; }
button.authorization-reviewees__count.performance-button { flex:none; height:var(--performance-authorization-count-height); padding:0 var(--spacing-2); border-radius:var(--performance-authorization-count-radius); background:var(--performance-authorization-count-background); color:var(--color-text-primary); font-family:inherit; font-weight:400; font-size:var(--font-size-md); line-height:var(--performance-popover-line-height); }
button.authorization-reviewees__count.performance-button:hover:not(:disabled), button.authorization-reviewees__count.performance-button:focus-visible { background:var(--performance-authorization-count-hover-background); color:var(--color-text-primary); }
.authorization-reviewees__list { margin:0; padding:0; list-style:none; }
</style>
