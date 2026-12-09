<script setup lang="ts">
import { computed } from 'vue'
import UiButton from '../ui/UiButton.vue'
import UiPageHeader from '../ui/UiPageHeader.vue'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformanceTemplatePreviewStep from './PerformanceTemplatePreviewStep.vue'

const props = defineProps<{ templateId: number | null; name?: string; canUse: boolean }>()
const emit = defineEmits<{ close: []; use: [] }>()
const title = computed(() => `预览${props.name || (props.templateId ? `模板 #${props.templateId}` : '绩效模板')}`)
</script>

<template>
  <PerformanceDialogShell
    :model-value="templateId !== null"
    :title="title"
    fullscreen
    dialog-class="performance-template-preview-dialog"
    @close="emit('close')"
  >
    <template #header="{ titleId, close }">
      <UiPageHeader class="template-preview-header" :title="title" :title-id="titleId" @back="close">
        <template #actions>
          <UiButton class="template-preview-use" variant="primary" :disabled="!canUse" @click="emit('use')">使用模板</UiButton>
        </template>
      </UiPageHeader>
    </template>
    <PerformanceTemplatePreviewStep v-if="templateId" :key="templateId" :template-id="templateId" />
  </PerformanceDialogShell>
</template>

<style scoped>
header.template-preview-header { position: relative; flex: none; border-bottom-color: var(--color-line-divider); }
.template-preview-header :deep(.full-screen-modal-header-left),
.template-preview-header :deep(.full-screen-modal-header-back) { height: var(--performance-control-height); }
.template-preview-header :deep(.full-screen-modal-header-back) { padding-block: var(--spacing-1); }
.template-preview-header :deep(.full-screen-modal-header-right) { padding-inline-start: var(--spacing-3); }
.template-preview-header .template-preview-use { padding-inline: var(--spacing-3); }
</style>
