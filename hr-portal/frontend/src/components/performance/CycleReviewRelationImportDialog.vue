<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { performanceReviewRelationsApi } from '@/api/performanceReviewRelations'
import { downloadBlob } from '@/utils/downloadBlob'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformanceSpreadsheetDropzone from './PerformanceSpreadsheetDropzone.vue'

const props = defineProps<{ modelValue: boolean; cycleId: number }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; imported: [count: number] }>()
const open = computed({ get: () => props.modelValue, set: value => emit('update:modelValue', value) })
const selectedFile = ref<File | null>(null)
const uploading = ref(false)
const downloading = ref(false)
const error = ref('')
let version = 0

watch([() => props.modelValue, () => props.cycleId], () => {
  version++
  selectedFile.value = null
  error.value = ''
  uploading.value = false
  downloading.value = false
})

function selectFile(files: FileList) {
  selectedFile.value = null
  error.value = ''
  if (files.length !== 1) error.value = '每次只能上传 1 个文件'
  else if (!/\.xlsx$/i.test(files[0].name) || !files[0].size) error.value = '请选择非空的 .xlsx 文件'
  else selectedFile.value = files[0]
}

async function getTemplate() {
  if (downloading.value || uploading.value) return
  const current = version
  downloading.value = true
  error.value = ''
  try {
    const blob = await performanceReviewRelationsApi.template(props.cycleId)
    if (current === version && props.modelValue) downloadBlob(blob, '项目合作关系导入模板.xlsx')
  } catch {
    if (current === version) error.value = '模板下载失败，请稍后重试'
  } finally {
    if (current === version) downloading.value = false
  }
}

async function submit() {
  if (!selectedFile.value || uploading.value || downloading.value) return
  const current = version
  uploading.value = true
  error.value = ''
  try {
    const { imported_count } = await performanceReviewRelationsApi.upload(props.cycleId, selectedFile.value)
    if (current !== version || !props.modelValue) return
    open.value = false
    emit('imported', imported_count)
  } catch (failure) {
    if (current !== version) return
    const detail = (failure as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : '导入失败，请检查文件后重试'
  } finally {
    if (current === version) uploading.value = false
  }
}
</script>

<template>
  <PerformanceDialogShell v-model="open" title="导入项目合作关系" :loading="uploading">
    <template #description>
      <div>可导入合作项目名称、项目经理和项目成员，本周期将依据此信息展示人员之间的项目合作关系。周期内项目启动前可导入，项目角色不影响任务派发。</div>
      <div>请先<UiButton variant="link" size="small" :disabled="downloading || uploading" @click="getTemplate">下载模板</UiButton>，填写后上传</div>
    </template>
    <PerformanceSpreadsheetDropzone
      accept=".xlsx"
      label="上传项目合作关系"
      icon-label="选择项目合作关系文件"
      hint="仅支持 Excel（.xlsx），最多上传 1 个文件"
      :filename="selectedFile?.name"
      :disabled="uploading"
      @select="selectFile"
    />
    <p v-if="error" class="relation-import-error" role="alert">{{ error }}</p>
    <template #footer>
      <div class="relation-import-actions">
        <UiButton variant="secondary" :disabled="uploading" @click="open = false">取消</UiButton>
        <UiButton variant="primary" :disabled="!selectedFile || downloading" :loading="uploading" @click="submit">确定</UiButton>
      </div>
    </template>
  </PerformanceDialogShell>
</template>

<style scoped>
.relation-import-error { margin: var(--spacing-3) 0 0; color: var(--performance-field-error-color); white-space: pre-line; overflow-wrap: anywhere; }
.relation-import-actions { display: flex; justify-content: flex-end; gap: var(--performance-dialog-footer-button-gap); }
.relation-import-actions > * { min-width: var(--performance-dialog-button-width); }
</style>
