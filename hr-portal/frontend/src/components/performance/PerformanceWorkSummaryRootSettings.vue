<script setup lang="ts">
import PerformanceCheckbox from './PerformanceCheckbox.vue'

export interface WorkSummaryRootSettings {
  hideDescription: boolean
  allowMultiple: boolean
  allowUnknown?: boolean
  allowView?: boolean
}

const props = withDefaults(defineProps<{ modelValue: WorkSummaryRootSettings; disabled?: boolean; writeDisabled?: boolean; allowMultipleEnabled?: boolean; allowUnknownEnabled?: boolean; allowViewEnabled?: boolean }>(), { allowMultipleEnabled: true, allowUnknownEnabled: false, allowViewEnabled: false })
const emit = defineEmits<{ 'update:modelValue': [value: WorkSummaryRootSettings] }>()

function update(patch: Partial<WorkSummaryRootSettings>) {
  if (props.disabled || (props.writeDisabled && Object.keys(patch).some(key => !['hideDescription', 'allowView'].includes(key)))) return
  emit('update:modelValue', { ...props.modelValue, ...patch })
}
</script>

<template>
  <div class="work-summary-root-settings" aria-label="工作总结整体设置">
    <fieldset v-if="allowViewEnabled" class="work-summary-setting-group work-summary-view-setting">
      <PerformanceCheckbox :model-value="modelValue.allowView !== false" label="允许查看" :disabled="disabled" @update:model-value="update({ allowView: $event })" />
      <div v-if="modelValue.allowView !== false" class="work-summary-view-options">
        <PerformanceCheckbox :model-value="modelValue.hideDescription" label="隐藏描述" :disabled="disabled" @update:model-value="update({ hideDescription: $event })" />
      </div>
    </fieldset>
    <fieldset v-else class="work-summary-setting-group">
      <legend>显示设置</legend>
      <PerformanceCheckbox :model-value="modelValue.hideDescription" label="隐藏描述" :disabled="disabled" @update:model-value="update({ hideDescription: $event })" />
    </fieldset>
    <fieldset v-if="allowMultipleEnabled" class="work-summary-setting-group">
      <legend>填写设置</legend>
      <PerformanceCheckbox :model-value="modelValue.allowMultiple" label="允许添加多个" :disabled="disabled || writeDisabled" @update:model-value="update({ allowMultiple: $event })" />
    </fieldset>
    <fieldset v-if="allowUnknownEnabled" class="work-summary-setting-group">
      <legend>评估设置</legend>
      <PerformanceCheckbox :model-value="modelValue.allowUnknown === true" label="评估时允许选择「不了解」" :disabled="disabled || writeDisabled" @update:model-value="update({ allowUnknown: $event })" />
      <span class="rating-unknown-description">开启后，若评估人选择「不了解」，则会跳过该评估内容中的所有问题。</span>
    </fieldset>
  </div>
</template>

<style scoped>
.work-summary-root-settings { display: flex; flex-direction: column; color: var(--color-text-primary); font: var(--font-weight-normal) var(--font-size-md)/var(--input-line-height) var(--font-sans); }
.work-summary-setting-group { display: flex; flex-direction: column; width: min(100%, var(--performance-content-settings-width)); min-width: 0; margin: 0; padding: 0; border: 0; }
.work-summary-setting-group + .work-summary-setting-group { margin-top: var(--spacing-6); }
.work-summary-setting-group legend { margin-bottom: var(--spacing-2); padding: 0; font-weight: var(--font-weight-semibold); }
.work-summary-setting-group :deep(.performance-checkbox) { width: auto; }
.work-summary-view-options { display: flex; flex-direction: column; width: 100%; margin-top: var(--spacing-2); padding: var(--spacing-4); background: var(--performance-review-readonly-surface); border-radius: var(--radius-md); }
.rating-unknown-description{margin-top:var(--spacing-1);margin-left:calc(var(--performance-checkbox-size) + var(--spacing-2));color:var(--performance-settings-text-secondary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}
</style>
