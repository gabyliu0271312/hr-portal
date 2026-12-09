<template>
  <div class="workflow-basic-fields">
    <div class="form-row"><div class="form-label"><span>环节名称</span><span class="required-mark">*</span></div><input v-model="node.name" class="form-control ui-field-state" :disabled="locked('name')" /></div>
    <div class="form-row"><div class="form-label">环节描述</div><PerformanceTextField v-model="node.description" type="textarea" :disabled="locked('description')" /></div>
  </div>
</template>

<script setup lang="ts">
import type { PerformanceWorkflowNode } from '@/api/performance'
import PerformanceTextField from './PerformanceTextField.vue'
defineProps<{ node: PerformanceWorkflowNode; locked: (field: string) => boolean }>()
</script>

<style scoped>
.workflow-basic-fields{width:100%;max-width:263.333px}.form-row{margin:0 0 20px}.form-label{display:flex;align-items:baseline;min-height:22px;color:#1f2329;font:600 14px/22px -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue","PingFang SC","Microsoft YaHei",sans-serif}.required-mark{margin-left:2px;color:#f54a45;font-family:SimSun,sans-serif;font-weight:400}.form-control{display:block;width:263.333px;max-width:100%;height:var(--control-height);margin-top:var(--spacing-2);padding:var(--performance-input-padding-y) var(--input-padding-x);box-sizing:border-box;border-width:.666667px;border-radius:var(--control-radius);font:400 var(--font-size-md)/var(--input-line-height) var(--font-sans)}.form-control:not(:disabled){background:var(--color-bg-card);color:var(--color-text-primary)}
</style>
