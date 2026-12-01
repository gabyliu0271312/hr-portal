<script setup lang="ts">
import { computed } from 'vue'
import type { PerformanceMoreReferenceUnit, PerformanceMoreReferenceUnits } from '@/api/performance'
import UiButton from '../ui/UiButton.vue'
import UiSurface from '../ui/UiSurface.vue'
import PerformanceAssessmentPreviewHeader from './PerformanceAssessmentPreviewHeader.vue'
import PerformanceContentSelectionFrame from './PerformanceContentSelectionFrame.vue'
import PerformanceVisibleLockIcon from './PerformanceVisibleLockIcon.vue'
import { resolveMoreReferenceUnits } from './performanceContentSettingsRules'

const props = defineProps<{
  units?: PerformanceMoreReferenceUnits
  pageName?: string
  editable?: boolean
  selectedGroup?: boolean
  selectedUnit?: PerformanceMoreReferenceUnit | null
  runtime?: boolean
  headingTag?: 'h2' | 'h4'
}>()
const emit = defineEmits<{ 'select-group': []; 'select-unit': [key: PerformanceMoreReferenceUnit] }>()
const rows = computed(() => resolveMoreReferenceUnits(props.units).filter(unit => props.editable || unit.viewable))
</script>

<template>
  <div v-if="runtime" class="more-reference-runtime">
    <template v-for="unit in rows" :key="unit.key">
      <slot name="unit" :unit="unit">
        <UiSurface class="more-reference-runtime__empty" radius="all" min-width="0" padding="var(--spacing-4) var(--spacing-5)" :data-more-reference-unit="unit.key">
          <component :is="headingTag || 'h2'" class="more-reference-runtime__title">{{ unit.name.trim() || unit.label }}</component>
          <p>暂无可查看内容</p>
        </UiSurface>
      </slot>
    </template>
  </div>
  <div v-else class="more-reference" :class="{ 'more-reference--edit': editable }">
    <h2 v-if="editable" class="more-reference__heading">
      <UiButton variant="text" class="more-reference__group-trigger" :aria-pressed="selectedGroup" @click="emit('select-group')">{{ pageName }}</UiButton>
    </h2>
    <PerformanceContentSelectionFrame
      v-for="unit in rows" :key="unit.key"
      tag="section" variant="item" class="more-reference__unit"
      :selected="editable && selectedUnit === unit.key"
      :data-more-reference-unit="unit.key"
      :role="editable ? 'button' : undefined" :tabindex="editable ? 0 : undefined"
      :aria-label="editable ? unit.name.trim() || unit.label : undefined"
      :aria-pressed="editable ? selectedUnit === unit.key : undefined"
      @click.stop="editable && emit('select-unit', unit.key)"
      @keydown.enter.self.stop="editable && emit('select-unit', unit.key)"
      @keydown.space.self.stop.prevent="editable && emit('select-unit', unit.key)"
    >
      <div class="more-reference__body" :class="{ 'more-reference__body--hidden': !unit.viewable }">
        <PerformanceAssessmentPreviewHeader class="more-reference__name" heading-tag="h3" :name="unit.name.trim() || unit.label" />
        <div class="more-reference__table" :style="{ '--more-reference-columns': unit.columns.length }">
          <div class="more-reference__columns"><span v-for="column in unit.columns" :key="column">{{ column }}</span></div>
          <div class="more-reference__placeholder">展示内容以实际数据为准</div>
        </div>
      </div>
      <span v-if="editable && !unit.viewable" class="more-reference__hidden-icon" role="img" aria-label="不显示"><PerformanceVisibleLockIcon aria-hidden="true" /></span>
    </PerformanceContentSelectionFrame>
  </div>
</template>

<style scoped>
.more-reference-runtime { display: flex; flex: 1 0 auto; flex-direction: column; gap: var(--spacing-3); }
.more-reference-runtime__title { margin: 0; font: var(--font-weight-semibold) var(--font-size-lg)/var(--performance-header-title-line-height) var(--font-sans); overflow-wrap: anywhere; }
.more-reference-runtime__empty p { margin: var(--spacing-3) 0 0; color: var(--performance-text-secondary); }
.more-reference .more-reference__heading { margin: 0; padding: 0; border-bottom: var(--ui-control-border-width) solid var(--performance-content-option-card-border); }
.more-reference__heading .more-reference__group-trigger { display: flex; justify-content: flex-start; width: 100%; height: auto; padding: var(--spacing-4) var(--spacing-6); border: 0; border-radius: 0; color: var(--color-text-primary); font: var(--font-weight-semibold) var(--page-title-size)/var(--page-title-line-height) var(--font-sans); white-space: normal; overflow-wrap: anywhere; text-align: start; }
.more-reference__heading .more-reference__group-trigger:hover, .more-reference__heading .more-reference__group-trigger:active { background: transparent; }
.more-reference__unit { padding-block: var(--spacing-4); }
.more-reference--edit .more-reference__unit { padding-inline: var(--spacing-6); cursor: pointer; }
.more-reference__unit:not([role='button'])::before { display: none; }
.more-reference__body--hidden { opacity: var(--performance-content-hidden-opacity); }
.more-reference .more-reference__name { margin: 0 0 var(--spacing-3); color: var(--color-text-primary); font-family: var(--font-sans); overflow-wrap: anywhere; }
.more-reference .more-reference__name::before { top: var(--spacing-1); height: var(--spacing-4); }
.more-reference__columns { display: grid; grid-template-columns: repeat(var(--more-reference-columns), minmax(0, 1fr)); padding: var(--spacing-3); background: var(--performance-page-surface); color: var(--performance-settings-text-secondary); font: var(--font-weight-semibold) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); overflow-wrap: anywhere; }
.more-reference__placeholder { padding: var(--spacing-3); color: var(--color-text-placeholder); font: var(--font-size-md)/var(--performance-settings-help-line-height) var(--font-sans); text-align: center; }
.more-reference__hidden-icon { position: absolute; inset-block-start: calc(var(--spacing-1) / 2); inset-inline-end: calc(var(--spacing-3) / 2); display: grid; place-items: center; width: var(--performance-icon-button-size); height: var(--performance-icon-button-size); color: var(--performance-content-unavailable-icon); pointer-events: none; }
</style>
