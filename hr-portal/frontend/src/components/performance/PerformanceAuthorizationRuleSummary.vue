<script setup lang="ts">
import { computed, onBeforeUnmount, ref, useId, watch } from 'vue'
import type { PerformanceAudienceGroup } from '@/api/performance'
import type { AuthorizationRuleOptions } from '@/composables/usePerformanceAuthorizationRuleOptions'
import { personAvatarProps } from '@/components/ui/personAvatar'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceConditionLogicGroup from './PerformanceConditionLogicGroup.vue'
import PerformancePopover from './PerformancePopover.vue'
import PerformanceSelectTag from './PerformanceSelectTag.vue'
import { normalizeCalibrationPersonLabel } from './performanceCalibrationRuleSummary'
import { authorizationRuleOperatorLabel, PERFORMANCE_CONDITION_FIELDS } from './performanceConditionFields'

const props = defineProps<{ scope: PerformanceAudienceGroup[]; options: AuthorizationRuleOptions }>()
const groups = computed(() => props.scope.filter(group => group.conditions.length).map(group => group.conditions.map(condition => {
  const field = condition.field ? PERFORMANCE_CONDITION_FIELDS[condition.field] : undefined
  return {
    label: props.options.fields.get(condition.field) ?? field?.label ?? condition.field,
    operator: authorizationRuleOperatorLabel(condition.operator),
    values: condition.values.map(value => {
      const person = field?.valueSource === 'people' ? props.options.people.get(value) : undefined
      const label = person ? normalizeCalibrationPersonLabel(person) : field?.valueSource === 'organization' ? props.options.departments.get(value) ?? value : value
      return { label, person }
    }),
  }
})))
const first = computed(() => groups.value[0]?.[0])
const moreConditions = computed(() => groups.value.length > 1 || (groups.value[0]?.length ?? 0) > 1)
const row = ref<HTMLElement>()
const probe = ref<HTMLElement>()
const button = ref<InstanceType<typeof UiButton>>()
const anchor = computed<HTMLElement | null>(() => button.value?.$el ?? null)
const fitting = ref(Infinity)
const overflow = computed(() => Boolean(first.value && (moreConditions.value || fitting.value < first.value.values.length + 1)))
const opened = ref(false)
const popoverId = useId()
let closeTimer: ReturnType<typeof setTimeout> | undefined
let overPopover = false

const show = () => { clearTimeout(closeTimer); opened.value = true }
const close = () => { clearTimeout(closeTimer); opened.value = false; overPopover = false }
function scheduleClose() {
  clearTimeout(closeTimer)
  closeTimer = setTimeout(() => {
    if (!overPopover && document.activeElement !== anchor.value && !anchor.value?.matches(':hover')) close()
  }, 120)
}

watch([row, probe, first, moreConditions], ([visible, measure, condition], _, cleanup) => {
  if (!visible || !measure || !condition) return
  const items = Array.from(measure.children)
  const marker = items.pop()
  const update = () => {
    const available = visible.clientWidth
    if (!available || !marker) return
    const gap = parseFloat(getComputedStyle(measure).columnGap) || 0
    let used = 0
    const ends = items.map((item, index) => (used += item.getBoundingClientRect().width + (index ? gap : 0)))
    const reserve = marker.getBoundingClientRect().width + gap
    fitting.value = !moreConditions.value && used <= available ? items.length : ends.filter(end => end + reserve <= available).length
    if (!overflow.value) close()
  }
  update()
  if (typeof ResizeObserver === 'undefined') return
  const observer = new ResizeObserver(update)
  observer.observe(visible)
  observer.observe(measure)
  cleanup(() => observer.disconnect())
}, { flush: 'post' })
onBeforeUnmount(close)
</script>

<template>
  <div v-if="first" class="auth-rule-summary">
    <div ref="row" class="auth-rule-summary__row">
      <span v-if="fitting > 0" class="auth-rule-summary__prefix">
        <PerformanceSelectTag class="auth-rule-summary__tag" :label="first.label" :closable="false" />
        <span>{{ first.operator }}</span>
      </span>
      <PerformanceSelectTag v-for="(value, index) in first.values.slice(0, Math.max(0, fitting - 1))" :key="index" class="auth-rule-summary__tag" :class="{ 'auth-rule-summary__person': value.person }" :label="value.label" :closable="false" :show-avatar="Boolean(value.person)" v-bind="personAvatarProps(value.person)" />
      <UiButton v-if="overflow" ref="button" class="auth-rule-summary__more" variant="link" aria-label="查看完整授权规则" :aria-describedby="opened ? popoverId : undefined" @mouseenter="show" @mouseleave="scheduleClose" @focus="show" @blur="scheduleClose" @click="show" @keydown.esc.stop="close">...</UiButton>
    </div>
    <div ref="probe" class="auth-rule-summary__row auth-rule-summary__measure" aria-hidden="true" inert>
      <span class="auth-rule-summary__prefix">
        <PerformanceSelectTag class="auth-rule-summary__tag" :label="first.label" :closable="false" />
        <span>{{ first.operator }}</span>
      </span>
      <PerformanceSelectTag v-for="(value, index) in first.values" :key="index" class="auth-rule-summary__tag" :class="{ 'auth-rule-summary__person': value.person }" :label="value.label" :closable="false" :show-avatar="Boolean(value.person)" />
      <span class="auth-rule-summary__more">...</span>
    </div>
    <PerformancePopover v-if="overflow" :id="popoverId" :visible="opened" :anchor="anchor" width="auto" max-width="var(--performance-popover-width)" max-height="var(--performance-popover-max-height)" name="authorization-rule-popover" close-on-outside @mouseenter="overPopover = true; show()" @mouseleave="overPopover = false; scheduleClose()" @close="close">
      <PerformanceConditionLogicGroup class="auth-rule-summary__details" :count="groups.length" operator="或">
        <template #default="{ index: groupIndex }">
          <PerformanceConditionLogicGroup class="auth-rule-summary__group" :count="groups[groupIndex].length" operator="且">
            <template #default="{ index }">
              <div class="auth-rule-summary__condition">
                <PerformanceSelectTag class="auth-rule-summary__tag" :label="groups[groupIndex][index].label" :closable="false" />
                <span>{{ groups[groupIndex][index].operator }}</span>
                <PerformanceSelectTag v-for="(value, valueIndex) in groups[groupIndex][index].values" :key="valueIndex" class="auth-rule-summary__tag" :class="{ 'auth-rule-summary__person': value.person }" :label="value.label" :closable="false" :show-avatar="Boolean(value.person)" v-bind="personAvatarProps(value.person)" />
              </div>
            </template>
          </PerformanceConditionLogicGroup>
        </template>
      </PerformanceConditionLogicGroup>
    </PerformancePopover>
  </div>
  <span v-else>--</span>
</template>

<style scoped>
.auth-rule-summary { position: relative; overflow: hidden; }
.auth-rule-summary__row, .auth-rule-summary__prefix, .auth-rule-summary__condition { display: flex; align-items: center; gap: var(--performance-authorization-rule-gap); }
.auth-rule-summary__row, .auth-rule-summary__prefix { white-space: nowrap; }
.auth-rule-summary__prefix { flex: none; }
.auth-rule-summary__measure { position: absolute; inset: 0 auto auto 0; width: max-content; visibility: hidden; }
.auth-rule-summary__tag.performance-select-shell__tag { --performance-select-tag-height: var(--ui-tag-height); --performance-select-tag-content-max-width: none; margin: 0; line-height: var(--ui-tag-height); }
.auth-rule-summary__person.performance-select-shell__tag { --performance-select-tag-radius: var(--radius-pill); padding-inline: var(--performance-member-pill-padding-left) var(--performance-member-pill-padding-right); }
.auth-rule-summary__person :deep(.performance-select-shell__tag-avatar) { width: var(--performance-member-avatar-size-sm); height: var(--performance-member-avatar-size-sm); flex-basis: var(--performance-member-avatar-size-sm); }
.auth-rule-summary__more { display: inline-flex; flex: none; justify-content: center; min-width: var(--performance-authorization-rule-overflow-width); height: var(--ui-tag-height); color: var(--color-text-primary); line-height: var(--ui-tag-height); }
.auth-rule-summary__more:focus-visible { outline: var(--ui-control-border-width) solid var(--color-primary); outline-offset: calc(-1 * var(--ui-control-border-width)); }
.auth-rule-summary__condition { flex-wrap: wrap; }
.auth-rule-summary__group + .auth-rule-summary__group, .auth-rule-summary__condition + .auth-rule-summary__condition { margin-top: var(--performance-rule-summary-row-gap); }
.auth-rule-summary__details .auth-rule-summary__tag { height: auto; min-height: var(--ui-tag-height); white-space: normal; }
.auth-rule-summary__details :deep(.performance-select-shell__tag-content) { white-space: normal; overflow-wrap: anywhere; }
</style>
