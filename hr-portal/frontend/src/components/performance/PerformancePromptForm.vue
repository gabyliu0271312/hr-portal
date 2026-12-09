<template>
  <div class="performance-prompt-form" :class="`performance-prompt-form--${variant}`">
    <PerformanceFormItem label="标题">
      <PerformanceTextField
        :model-value="modelValue.title"
        aria-label="标题"
        @update:model-value="updateField('title', $event)"
      />
    </PerformanceFormItem>

    <PerformanceFormItem label="提示内容" required :invalid="Boolean(invalid && !modelValue.content.trim())" error-message="提示内容为必填">
      <PerformanceTextField
        type="textarea"
        :model-value="modelValue.content"
        :maxlength="2000"
        show-count
        aria-label="提示内容"
        @update:model-value="updateField('content', $event)"
      />
    </PerformanceFormItem>

    <PerformanceFormItem label="颜色" required>
      <PerformancePromptColorPicker :model-value="modelValue.color" @update:model-value="updateField('color', $event)" />
      <PerformanceCheckbox class="prompt-show-icon" :model-value="modelValue.showIcon === true" label="显示icon" @update:model-value="updateField('showIcon', $event)" />
    </PerformanceFormItem>

    <PerformanceFormItem label="适用的被评估人范围" required>
      <PerformanceRadioGroup
        :model-value="modelValue.scope"
        :options="scopeOptions"
        :disabled="scopeDisabled"
        direction="vertical"
        gap="var(--spacing-2)"
        aria-label="适用的被评估人范围"
        @update:model-value="updateField('scope', $event as PerformancePromptValue['scope'])"
      />
    </PerformanceFormItem>
  </div>
</template>

<script setup lang="ts">
import PerformanceRadioGroup from './PerformanceRadioGroup.vue'
import PerformanceFormItem from './PerformanceFormItem.vue'
import PerformanceCheckbox from './PerformanceCheckbox.vue'
import PerformancePromptColorPicker from './PerformancePromptColorPicker.vue'
import PerformanceTextField from './PerformanceTextField.vue'

import type { PerformancePromptValue } from '@/api/performance'
export type { PerformancePromptValue } from '@/api/performance'

const props = withDefaults(defineProps<{
  modelValue: PerformancePromptValue
  invalid?: boolean
  variant?: 'default' | 'inline'
  scopeDisabled?: boolean
}>(), {
  invalid: false,
  variant: 'default',
})

const scopeOptions = [{ value: 'all', label: '全部成员' }, { value: 'cycle', label: '在周期提示范围中配置具体范围' }]
const emit = defineEmits<{
  'update:modelValue': [value: PerformancePromptValue]
}>()

function updateField<Key extends keyof PerformancePromptValue>(key: Key, value: PerformancePromptValue[Key]) {
  if (key === 'scope' && props.scopeDisabled) return
  emit('update:modelValue', { ...props.modelValue, [key]: value })
}
</script>

<style scoped>
.performance-prompt-form { min-width: 0; width: 100%; max-width: var(--performance-content-width); }
.prompt-show-icon { margin-top: var(--spacing-2); }
.performance-prompt-form--inline :deep(.performance-form-item) { margin-bottom: var(--performance-input-field-gap); }
</style>
