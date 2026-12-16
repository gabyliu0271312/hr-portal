<script setup lang="ts">
import UiButton from '../ui/UiButton.vue'
import PerformanceIconButton from './PerformanceIconButton.vue'

const props = withDefaults(defineProps<{
  allowed: boolean
  op?: 'V' | 'C' | 'U' | 'D' | 'E'
  disabled?: boolean
  danger?: boolean
  variant?: 'primary' | 'secondary' | 'text' | 'danger'
  ariaLabel?: string
  icon?: string
  iconVariant?: 'default' | 'outlined' | 'contextual' | 'menu'
}>(), {
  op: 'U',
  disabled: false,
  danger: false,
  variant: 'text',
  ariaLabel: undefined,
})

</script>

<template>
  <PerformanceIconButton v-if="props.allowed && icon" :icon="icon" :label="ariaLabel || ''" :variant="iconVariant" :disabled="disabled" />
  <UiButton
    v-else-if="props.allowed"
    :variant="danger ? 'danger' : variant"
    :disabled="disabled"
    :aria-label="ariaLabel"
  >
    <slot />
  </UiButton>
</template>
