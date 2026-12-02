<template>
  <PerformanceDialogShell v-model="open" title="导入" :loading="uploading">
    <PerformancePromptNotice type="warning" multiline>请先下载模板,填写被评估人和360°评估人后上传,上传后将全量替换原导入数据</PerformancePromptNotice>
    <div class="invite-import__template">
      <UiButton variant="link" :disabled="uploading || downloading" @click="downloadTemplate">下载模板</UiButton>
    </div>
    <div class="invite-import__drop" @dragover.prevent @drop.prevent="onDrop">
      <input ref="fileInput" type="file" accept=".xls,.xlsx" aria-label="上传默认邀请名单" hidden :disabled="uploading" @change="onFileChange" />
      <div>拖拽文件至此，或<UiButton variant="link" :disabled="uploading" @click="fileInput?.click()">选择文件上传</UiButton></div>
      <small>仅支持格式：XLS，XLSX，大小不超过 50MB</small>
      <span v-if="selectedFile" class="invite-import__filename" role="status">{{ selectedFile.name }}</span>
    </div>
    <p v-if="errorMessage" class="invite-import__error" role="alert">{{ errorMessage }}</p>
    <template #footer>
      <div class="invite-import__actions">
        <UiButton variant="primary" :disabled="!selectedFile" :loading="uploading" @click="previewImport">确定</UiButton>
        <UiButton variant="secondary" :disabled="uploading" @click="open = false">取消</UiButton>
      </div>
    </template>
  </PerformanceDialogShell>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { performanceProjectApi, type PerformanceProjectDefaultInvitePair } from '@/api/performance'
import UiButton from '../ui/UiButton.vue'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'

const props = defineProps<{ modelValue: boolean; projectId: number }>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  preview: [items: PerformanceProjectDefaultInvitePair[]]
}>()

const maxFileSize = 50 * 1024 * 1024
const open = computed({ get: () => props.modelValue, set: value => emit('update:modelValue', value) })
const fileInput = ref<HTMLInputElement>()
const selectedFile = ref<File | null>(null)
const errorMessage = ref('')
const uploading = ref(false)
const downloading = ref(false)

watch(() => props.modelValue, visible => {
  if (visible) {
    selectedFile.value = null
    errorMessage.value = ''
  }
})

function selectFile(files: FileList | null | undefined) {
  if (uploading.value || !files?.length) return
  selectedFile.value = null
  errorMessage.value = ''
  const file = files[0]
  if (files.length !== 1) errorMessage.value = '每次只能上传一个文件'
  else if (!/\.xlsx?$/i.test(file.name)) errorMessage.value = '请选择 .xls 或 .xlsx 文件'
  else if (file.size > maxFileSize) errorMessage.value = '文件大小不能超过 50 MB'
  else if (!file.size) errorMessage.value = '请选择非空文件'
  else selectedFile.value = file
}
function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement
  selectFile(input.files)
  input.value = ''
}
function onDrop(event: DragEvent) { selectFile(event.dataTransfer?.files) }

async function downloadTemplate() {
  if (downloading.value || uploading.value) return
  downloading.value = true
  errorMessage.value = ''
  try {
    const blob = await performanceProjectApi.downloadDefaultInviteTemplate(props.projectId)
    if (!props.modelValue) return
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = '360°默认邀请名单模板.xlsx'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 0)
  } catch {
    errorMessage.value = '模板下载失败，请稍后重试'
  } finally {
    downloading.value = false
  }
}

async function previewImport() {
  if (!selectedFile.value || uploading.value) return
  fileInput.value?.closest<HTMLElement>('[role="dialog"]')?.focus()
  uploading.value = true
  errorMessage.value = ''
  try {
    const { items } = await performanceProjectApi.previewDefaultInviteImport(props.projectId, selectedFile.value)
    if (!props.modelValue) return
    emit('preview', items)
    open.value = false
  } catch (error: any) {
    const detail = error?.response?.data?.detail
    errorMessage.value = typeof detail === 'string' ? detail : '导入失败，请检查文件后重试'
  } finally {
    uploading.value = false
  }
}
</script>

<style scoped>
.invite-import__template { margin-block: var(--spacing-4) var(--spacing-3); }
.invite-import__drop { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: var(--spacing-1); min-block-size: calc(var(--spacing-8) * 4 - var(--spacing-1)); padding: var(--spacing-6); box-sizing: border-box; border: var(--ui-control-border-width) dashed var(--color-border); border-radius: var(--radius-md); color: var(--color-text-secondary); text-align: center; }
.invite-import__drop small, .invite-import__filename { width: 100%; overflow-wrap: anywhere; }
.invite-import__filename { margin-top: var(--spacing-2); color: var(--color-text-primary); }
.invite-import__error { margin: var(--spacing-3) 0 0; color: var(--performance-field-error-color); }
.invite-import__actions { display: flex; justify-content: flex-end; gap: var(--performance-dialog-footer-button-gap); }
</style>
