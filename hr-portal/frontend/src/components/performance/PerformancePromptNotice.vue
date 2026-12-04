<template>
  <div class="prompt-notice" :class="{ 'prompt-notice--multiline': multiline, 'prompt-notice--action': actionLayout }" :style="{ backgroundColor: definition.noticeBackground }">
    <span class="prompt-notice__icon" :style="{ color: definition.iconColor }" aria-hidden="true"><slot name="icon"><svg width="16" height="16" viewBox="0 0 24 24" fill="none"><path :d="definition.iconPath" fill="currentColor" /><path :d="definition.iconInnerPath" fill="var(--performance-prompt-icon-inner)" /></svg></slot></span>
    <div class="prompt-notice__text"><slot>{{ definition.label }}</slot></div>
  </div>
</template>
<script lang="ts">
export type PromptColorKey = 'info' | 'warning' | 'error' | 'success'
export const promptDefinitions = {
  info: { label:'用于常规提示', noticeBackground:'var(--performance-prompt-info-background)', iconColor:'var(--performance-prompt-info-icon)', iconPath:'M12 23c6.075 0 11-4.925 11-11S18.075 1 12 1 1 5.925 1 12s4.925 11 11 11Z', iconInnerPath:'M13 7.5a1 1 0 1 0-2 0 1 1 0 0 0 2 0Zm-2 4v4h-.5a1 1 0 1 0 0 2h3a1 1 0 1 0 0-2H13c0-.667 0-1.333.002-2 0-1.001.002-2.002 0-3.004a.998.998 0 0 0-.998-.996H11a1 1 0 1 0 0 2Z' },
  warning: { label:'用于警示提示', noticeBackground:'var(--performance-prompt-warning-background)', iconColor:'var(--performance-prompt-warning-icon)', iconPath:'M12 23c6.075 0 11-4.925 11-11S18.075 1 12 1 1 5.925 1 12s4.925 11 11 11Z', iconInnerPath:'M13 7.5a1 1 0 1 0-2 0 1 1 0 0 0 2 0Zm-2 4v4h-.5a1 1 0 1 0 0 2h3a1 1 0 1 0 0-2H13c0-.667 0-1.333.002-2 0-1.001.002-2.002 0-3.004a.998.998 0 0 0-.998-.996H11a1 1 0 1 0 0 2Z' },
  error: { label:'用于较强负面内容提示', noticeBackground:'var(--performance-prompt-error-background)', iconColor:'var(--performance-prompt-error-icon)', iconPath:'M12 23C5.925 23 1 18.075 1 12S5.925 1 12 1s11 4.925 11 11-4.925 11-11 11Z', iconInnerPath:'M7.465 8.879 10.585 12l-3.12 3.121a1 1 0 1 0 1.414 1.414L12 13.415l3.121 3.12a1 1 0 1 0 1.415-1.414L13.414 12l3.122-3.121a1 1 0 0 0-1.415-1.415l-3.12 3.122-3.122-3.122A1 1 0 0 0 7.465 8.88Z' },
  success: { label:'用于正向内容提示', noticeBackground:'var(--performance-prompt-success-background)', iconColor:'var(--performance-prompt-success-icon)', iconPath:'M11.996 22.98c-6.067 0-10.983-4.918-10.983-10.984S5.93 1.013 11.996 1.013c6.066 0 10.983 4.917 10.983 10.983 0 6.066-4.917 10.984-10.983 10.984Z', iconInnerPath:'M17.537 10.746a1.38 1.38 0 0 0-.005-1.95 1.378 1.378 0 0 0-1.95-.005l-4.89 4.89-2.285-2.285a1.375 1.375 0 0 0-1.942.012 1.373 1.373 0 0 0-.013 1.942c1.178 1.175 2.356 2.348 3.53 3.528.392.394 1.03.394 1.422 0 2.037-2.051 4.087-4.09 6.133-6.132Z' }
} as const
export function promptTypeForColor(color: string): PromptColorKey {
  return ({ '#3b82f6': 'info', '#f97316': 'warning', '#ef4444': 'error', '#10b981': 'success' } as Record<string, PromptColorKey>)[color.toLowerCase()] || 'info'
}
</script>
<script setup lang="ts">
import { computed } from 'vue'
const props = withDefaults(defineProps<{ type: PromptColorKey; multiline?: boolean; actionLayout?: boolean }>(), { multiline: false, actionLayout: false })
const definition = computed(() => promptDefinitions[props.type])
</script>
<style scoped>
.prompt-notice{display:flex;align-items:center;overflow:hidden;min-height:0;padding:var(--performance-prompt-padding-y) 0 var(--performance-prompt-padding-y) var(--performance-prompt-padding-left);box-sizing:border-box;border-radius:var(--radius-md);color:var(--color-text-primary);font:var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.prompt-notice__icon{display:block;align-self:baseline;width:var(--performance-prompt-icon-size);height:var(--performance-prompt-icon-size);flex:none;margin:var(--performance-prompt-icon-margin-top) var(--performance-prompt-icon-gap) 0 0;line-height:0}.prompt-notice__icon svg{display:block;width:var(--performance-prompt-icon-size);height:var(--performance-prompt-icon-size)}.prompt-notice__text{display:-webkit-box;overflow:hidden;margin-bottom:var(--ui-notice-text-bottom-gap);padding-right:var(--performance-prompt-text-padding-right);word-break:break-word;white-space:nowrap}.prompt-notice--multiline{align-items:flex-start}.prompt-notice--multiline .prompt-notice__text{display:block;min-width:0;white-space:normal}
.prompt-notice--action { padding-inline-end: var(--performance-prompt-action-inset); }
.prompt-notice--action .prompt-notice__text {
  display: block;
  flex: 1;
  min-width: 0;
  margin-bottom: 0;
  padding-right: 0;
  overflow: visible;
}
</style>
