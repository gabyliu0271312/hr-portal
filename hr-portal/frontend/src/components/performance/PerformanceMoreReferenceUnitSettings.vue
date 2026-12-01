<script setup lang="ts">
import { computed, ref } from 'vue'
import type { PerformanceMoreReferenceUnit } from '@/api/performance'
import UiCheckbox from '../ui/UiCheckbox.vue'
import PerformanceTextField from './PerformanceTextField.vue'
import { MORE_REFERENCE_UNIT_DEFINITIONS } from './performanceContentSettingsRules'

const props = defineProps<{
  unitKey: PerformanceMoreReferenceUnit
  name: string
  viewable: boolean
  lastVisible: boolean
  disabled?: boolean
}>()
const emit = defineEmits<{ 'update:name': [value: string]; 'update:viewable': [value: boolean] }>()
const unit = computed(() => MORE_REFERENCE_UNIT_DEFINITIONS[props.unitKey])
const invalidName = computed(() => !props.name.trim() || props.name.trim().length > 100)
const visibilityBlocked = ref(false)
function guardVisibility(event: Event) {
  const input = event.target as HTMLInputElement
  visibilityBlocked.value = props.lastVisible && !input.checked
  if (visibilityBlocked.value) input.checked = true
}
</script>

<template>
  <div class="more-reference-settings">
    <label for="more-reference-unit-name" class="more-reference-settings__label">名称<span class="more-reference-settings__required" aria-hidden="true">*</span></label>
    <PerformanceTextField input-id="more-reference-unit-name" aria-label="名称" variant="feishu-input" :model-value="name" :maxlength="100" :disabled="disabled" :invalid="invalidName" @update:model-value="emit('update:name', $event)" />
    <div v-if="invalidName" class="more-reference-settings__message" role="alert">名称长度必须为 1-100</div>
    <div class="more-reference-settings__display">
      <div class="more-reference-settings__label">{{ unit.label }}设置</div>
      <div @change.capture="guardVisibility">
        <UiCheckbox :model-value="viewable" :disabled="disabled" @update:model-value="emit('update:viewable', $event)">显示{{ unit.label }}</UiCheckbox>
      </div>
      <div class="more-reference-settings__help">{{ unit.description }}</div>
      <div v-if="visibilityBlocked" class="more-reference-settings__message" role="status">至少开启一项</div>
    </div>
  </div>
</template>

<style scoped>
.more-reference-settings { padding-inline: var(--spacing-5); color: var(--color-text-primary); font: var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
.more-reference-settings__label { display: block; margin-bottom: var(--spacing-2); font-weight: var(--font-weight-semibold); }
.more-reference-settings__required { margin-inline-start: calc(var(--spacing-1) / 2); color: var(--performance-field-error-color); }
.more-reference-settings :deep(.feishu-input-wrap) { height: var(--performance-more-reference-input-height); }
.more-reference-settings :deep(.feishu-input-wrap:has(.error)) { border-color: var(--performance-field-border-invalid); }
.more-reference-settings__display { margin-top: calc(var(--spacing-6) + var(--spacing-1)); }
.more-reference-settings__display :deep(.ui-checkbox) { min-height: var(--performance-input-line-height); }
.more-reference-settings__help { padding-inline-start: var(--spacing-6); color: var(--performance-settings-text-secondary); font: var(--font-size-xs)/var(--performance-member-status-line-height) var(--font-sans); }
.more-reference-settings__message { margin-top: var(--spacing-1); color: var(--performance-field-error-color); }
</style>
