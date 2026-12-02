<template>
  <component :is="variant === 'sidebar' ? 'div' : 'h1'" class="reference-cycle-heading" :class="`reference-cycle-heading--${variant}`">
    <el-dropdown
      ref="dropdown"
      class="reference-cycle-dropdown"
      trigger="click"
      placement="bottom-start"
      :show-arrow="variant !== 'reference'"
      :persistent="variant === 'reference'"
      max-height="calc(var(--performance-reference-cycle-menu-height) - 2 * var(--ui-control-border-width))"
      :popper-options="{ modifiers: [{ name: 'offset', options: { offset: [0, 4] } }] }"
      popper-class="reference-cycle-popper"
      @visible-change="onVisibleChange"
      @command="$emit('update:modelValue', $event)"
    >
      <UiButton ref="trigger" class="reference-cycle-trigger cycle-picker" variant="link" :aria-label="`切换绩效周期：${title}`" :aria-expanded="expanded" @keydown.esc="close">
        <span class="reference-cycle-title cycle-picker-text">{{ title }}</span>
        <svg v-if="variant === 'sidebar'" class="reference-cycle-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="M11.22 18.46a1 1 0 0 0 1.56 0l8.305-10.334a1 1 0 0 0-.78-1.626H3.696a1 1 0 0 0-.78 1.626L11.22 18.46Z" fill="currentColor" /></svg>
        <DownOutlinedIcon v-else class="reference-cycle-arrow" :class="{ expanded: variant === 'reference' && expanded }" />
      </UiButton>
      <template #dropdown>
        <div class="reference-cycle-options" @keydown.esc.stop.prevent="close">
          <el-dropdown-menu class="reference-cycle-menu">
            <el-dropdown-item v-if="loading || failed || !cycles.length" class="reference-cycle-option" disabled>
              {{ loading ? '正在加载周期…' : failed ? '周期加载失败，请关闭后重试' : variant === 'reference' ? '暂无可查看的历史周期' : '暂无绩效周期' }}
            </el-dropdown-item>
            <el-dropdown-item
              v-for="option in options"
              :key="option.id"
              class="reference-cycle-option"
              :class="{ selected: option.id === String(modelValue) }"
              :command="option.id"
              :aria-current="option.id === String(modelValue) ? 'true' : undefined"
            >
              <span class="reference-cycle-option__text">
                <span class="reference-cycle-option__name">{{ option.name }}<span v-if="option.status" class="reference-cycle-option__status">{{ option.status }}</span></span>
                <span class="reference-cycle-option__dates">起止时间：{{ option.start }} - {{ option.end }}</span>
              </span>
              <PerformanceSymbol v-if="option.id === String(modelValue)" name="ListCheckBoldOutlined" class="reference-cycle-option__check" />
            </el-dropdown-item>
          </el-dropdown-menu>
        </div>
      </template>
    </el-dropdown>
  </component>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElDropdown, ElDropdownItem, ElDropdownMenu } from 'element-plus'
import type { PerformanceCycleNavigationItem } from '@/api/performance'
import type { PerformanceReferenceCycle } from '@/api/performanceReferenceDetail'
import DownOutlinedIcon from './DownOutlinedIcon.vue'
import PerformanceSymbol from './PerformanceSymbol.vue'
import UiButton from '@/components/ui/UiButton.vue'

const props = withDefaults(defineProps<{
  modelValue: string | number | null
  title: string
  cycles: Array<PerformanceReferenceCycle | PerformanceCycleNavigationItem>
  variant?: 'reference' | 'workbench' | 'sidebar'
  loading?: boolean
  failed?: boolean
}>(), { variant: 'reference' })
const emit = defineEmits<{ 'update:modelValue': [openingId: string]; open: [] }>()
const expanded = ref(false)
const dropdown = ref<InstanceType<typeof ElDropdown>>()
const trigger = ref<InstanceType<typeof UiButton>>()
const formatter = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' })
const date = (value: string | null) => value ? formatter.format(new Date(value)) : '—'
const options = computed(() => props.cycles.map(cycle => 'opening_id' in cycle ? {
  id: String(cycle.opening_id), name: cycle.cycle_name, start: date(cycle.start_at), end: date(cycle.end_at), status: cycle.status_label,
} : {
  id: String(cycle.cycle_id), name: cycle.cycle_name, start: date(cycle.cycle_start_at), end: date(cycle.cycle_end_at),
}))
function onVisibleChange(visible: boolean) {
  expanded.value = visible
  if (visible) emit('open')
}
function close() {
  if (!expanded.value) return
  dropdown.value?.handleClose()
  trigger.value?.$el.focus({ preventScroll: true })
}
</script>

<style scoped>
.reference-cycle-heading { margin: 0 0 var(--spacing-4); max-width: var(--performance-reference-cycle-trigger-width); font: var(--font-weight-semibold) var(--font-size-xl)/var(--page-title-line-height) var(--font-sans); }
.reference-cycle-heading--sidebar { margin: 0; font-size: var(--font-size-md); }
.reference-cycle-dropdown { max-width: 100%; vertical-align: top; font: inherit; }
.reference-cycle-dropdown .reference-cycle-trigger { min-width: 0; max-width: 100%; height: auto; color: var(--color-text-primary); font: inherit; }
.reference-cycle-dropdown .reference-cycle-trigger:hover:not(:disabled) { color: var(--color-text-primary); }
.reference-cycle-heading--sidebar .reference-cycle-trigger { height: var(--performance-control-height-compact); padding-inline: var(--spacing-1); }
.reference-cycle-heading--sidebar .reference-cycle-trigger:hover:not(:disabled) { background: var(--performance-menu-item-hover-background); }
.reference-cycle-trigger :deep(.performance-button__content) { gap: var(--spacing-2); }
.reference-cycle-title { overflow: hidden; text-overflow: ellipsis; }
.reference-cycle-arrow { flex: 0 0 var(--performance-header-icon-size); width: var(--performance-header-icon-size); height: var(--performance-header-icon-size); color: var(--performance-text-secondary); }
.reference-cycle-heading--sidebar .reference-cycle-arrow { flex-basis: var(--spacing-3); width: var(--spacing-3); height: var(--spacing-3); }
.reference-cycle-arrow.expanded { transform: rotate(180deg); }
:global(.el-popper.reference-cycle-popper) { width: min(var(--performance-reference-cycle-menu-width), calc(100vw - 2 * var(--spacing-6))); box-sizing: border-box; border: var(--ui-control-border-width) solid var(--perf-n-300); border-radius: var(--radius-md); background: var(--color-bg-card); box-shadow: var(--performance-popover-shadow); }
:global(.el-popper.reference-cycle-popper.is-light .el-popper__arrow::before) { border-color: var(--perf-n-300); background: var(--color-bg-card); }
.reference-cycle-options :deep(.reference-cycle-menu) { display: grid; row-gap: var(--performance-reference-cycle-option-gap); padding: var(--performance-cycle-menu-padding); }
.reference-cycle-options :deep(.reference-cycle-menu > .reference-cycle-option) { display: flex; justify-content: space-between; gap: var(--spacing-2); margin: var(--performance-cycle-menu-item-margin); padding: var(--performance-cycle-menu-item-padding); border-radius: var(--radius-sm); color: var(--color-text-primary); }
.reference-cycle-options :deep(.reference-cycle-menu > .reference-cycle-option:not(.is-disabled):focus) { background: var(--perf-n-100); color: var(--color-text-primary); }
.reference-cycle-options :deep(.reference-cycle-menu > .reference-cycle-option.selected:not(.is-disabled)) { color: var(--color-primary-hover); }
.reference-cycle-option__text { display: grid; min-width: 0; }
.reference-cycle-option__name { overflow: hidden; font-size: var(--font-size-md); line-height: var(--line-height-base); text-overflow: ellipsis; white-space: nowrap; }
.reference-cycle-option__status { margin-inline-start: var(--spacing-2); font-size: var(--font-size-xs); }
.reference-cycle-option__dates { color: var(--color-text-placeholder); font-size: var(--font-size-xs); line-height: var(--performance-reference-cycle-date-line-height); }
.reference-cycle-option__check { flex: 0 0 var(--performance-select-check-size); width: var(--performance-select-check-size); height: var(--performance-select-check-size); color: var(--performance-select-check-color); }
</style>
