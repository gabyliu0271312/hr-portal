<template>
  <UiFixedActionBar class="workflow-errors">
    <div class="errors-header">
      <div class="errors-heading">
        <strong>错误信息<span class="errors-count" role="status">（{{ errors.length }}处设置需调整）</span></strong>
        <UiButton class="errors-check" size="small" @click="emit('check')">
          <RefreshRight class="errors-icon" aria-hidden="true" />
          检查
        </UiButton>
      </div>
      <UiButton
        class="errors-toggle"
        size="small"
        variant="text"
        :aria-label="expanded ? '收起错误信息' : '展开错误信息'"
        :aria-expanded="expanded"
        aria-controls="workflow-errors-list"
        @click="expanded = !expanded"
      >
        <DownOutlinedIcon class="errors-icon" :class="{ 'is-up': !expanded }" aria-hidden="true" />
      </UiButton>
    </div>
    <div id="workflow-errors-list" class="errors-body" :class="{ 'is-folded': !expanded }" :aria-hidden="!expanded">
      <ol class="errors-list" role="list">
        <li v-for="(error, index) in errors" :key="`${index}-${error}`" class="workflow-validation-error">
          <span aria-hidden="true">{{ index + 1 }}.</span><span>{{ error }}</span>
        </li>
      </ol>
    </div>
  </UiFixedActionBar>
</template>

<script setup lang="ts">
import { RefreshRight } from '@element-plus/icons-vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiFixedActionBar from '@/components/ui/UiFixedActionBar.vue'
import DownOutlinedIcon from './DownOutlinedIcon.vue'

defineProps<{ errors: string[] }>()
const expanded = defineModel<boolean>('expanded', { required: true })
const emit = defineEmits<{ check: [] }>()
</script>

<style scoped>
.workflow-errors {
  display: block;
  min-height: 0;
  padding: 0;
  background: var(--perf-n-0);
  box-shadow: var(--performance-popover-shadow);
  color: var(--perf-n-900);
  font-size: var(--font-size-md);
}
.errors-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  min-height: calc(var(--spacing-7) + var(--spacing-1));
  box-sizing: border-box;
  padding-inline: var(--spacing-5);
  border: var(--performance-rule-button-border-width) solid var(--perf-n-300);
  background: var(--perf-n-50);
}
.errors-heading { display: flex; align-items: center; gap: var(--spacing-4); }
.errors-heading strong { font-weight: var(--font-weight-semibold); }
.errors-count { color: var(--color-text-danger-strong); }
.errors-check.performance-button {
  min-width: 0;
  width: auto;
  height: var(--spacing-6);
  padding-inline: var(--spacing-2);
  border-width: var(--performance-rule-button-border-width);
  font-size: var(--font-size-xs);
  font-weight: var(--font-weight-normal);
}
.errors-check :deep(.performance-button__content) { gap: var(--ui-control-border-width); }
.errors-toggle.performance-button {
  flex: none;
  width: auto;
  height: var(--spacing-6);
  padding: 0;
  border: 0;
  color: var(--perf-n-600);
}
.errors-icon { display: block; width: var(--font-size-md); height: var(--font-size-md); }
.errors-icon.is-up { transform: rotate(180deg); }
.errors-body {
  display: grid;
  grid-template-rows: 1fr;
  transition: grid-template-rows var(--duration-base) var(--ease-standard);
}
.errors-body.is-folded {
  grid-template-rows: 0fr;
  opacity: 0;
  transition: grid-template-rows var(--duration-base) var(--ease-standard), opacity var(--duration-base) var(--ease-standard);
}
.errors-list {
  min-height: 0;
  max-height: 50vh;
  overflow: auto;
  margin: 0;
  padding: 0;
  list-style: none;
}
.workflow-validation-error {
  display: flex;
  gap: var(--spacing-1);
  padding: var(--spacing-2) var(--spacing-5);
  border-bottom: var(--performance-rule-button-border-width) solid var(--perf-n-300);
  line-height: var(--performance-popover-line-height);
}
.workflow-validation-error:last-child { border-bottom-color: transparent; }
@media (prefers-reduced-motion: reduce) {
  .errors-body, .errors-body.is-folded { transition: none; }
}
</style>
