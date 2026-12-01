<template>
  <span class="performance-rating-tag" :class="{ 'performance-rating-tag--compact': compact }" :style="{ backgroundColor: performanceLevelBackground(color), color: labelColor }" :title="title || label">
    <span class="rating-tag-label">{{ label }}</span>
  </span>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { performanceLevelBackground, performanceLevelForeground } from './performanceColorOptions'
const props = defineProps<{ label: string; color?: string; foreground?: string; compact?: boolean; title?: string }>()
/* 前景色优先取档位自身配置（评估题里选中的那颗胶囊的实际颜色），其次按档位色推导 */
const labelColor = computed(() => props.foreground || (props.color ? performanceLevelForeground(props.color) : undefined))
</script>

<style scoped>
.performance-rating-tag { display: inline-flex; align-items: center; justify-content: center; box-sizing: border-box; min-width: var(--performance-member-rating-min-width); max-width: 100%; height: var(--spacing-6); padding: 0 var(--spacing-25); border-radius: var(--radius-pill); color: var(--color-text-primary); font-size: var(--font-size-md); font-weight: normal; line-height: var(--performance-button-line-height); text-align: center; vertical-align: top; }
.performance-rating-tag--compact { min-width: var(--spacing-8); height: var(--spacing-5); font-size: var(--font-size-xs); line-height: var(--performance-button-line-height-small); }
.rating-tag-label { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
</style>
