<template>
  <PerformanceDialogShell v-model="open" title="导入" :loading="uploading">
    <PerformancePromptNotice class="invite-import__notice" type="info" multiline>请先<UiButton class="invite-import__download" variant="link" :disabled="uploading || downloading" @click="downloadTemplate">下载模板</UiButton>,填写被评估人和360°评估人后上传,上传后将全量替换原导入数据</PerformancePromptNotice>
    <div class="invite-import__drop" @dragover.prevent @drop.prevent="onDrop">
      <input ref="fileInput" type="file" accept=".xls,.xlsx" aria-label="上传默认邀请名单" hidden :disabled="uploading" @change="onFileChange" />
      <UiButton class="invite-import__icon-button" variant="link" aria-label="选择默认邀请名单文件" :disabled="uploading" @click="fileInput?.click()">
        <svg class="invite-import__file-icon" viewBox="0 0 24 24" fill="none" data-icon="FileAddColorful" aria-hidden="true">
          <path fill="var(--performance-primary-bright)" d="M3 3a2 2 0 0 1 2-2h9.586a1 1 0 0 1 .707.293l5.414 5.414a1 1 0 0 1 .293.707V21a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V3Z" />
          <path fill="#0442d2" opacity=".7" d="M15 1.483a.2.2 0 0 1 .341-.142L20.66 6.66a.2.2 0 0 1-.142.341H17a2 2 0 0 1-2-2V1.483Z" />
          <path fill="var(--color-bg-card)" d="M12 9a.75.75 0 0 0-.75.75v3.5h-3.5a.75.75 0 0 0 0 1.5h3.5v3.5a.75.75 0 0 0 1.5 0v-3.5h3.5a.75.75 0 0 0 0-1.5h-3.5v-3.5A.75.75 0 0 0 12 9Z" />
        </svg>
      </UiButton>
      <div>拖拽文件至此，或<UiButton variant="text" size="small" :disabled="uploading" @click="fileInput?.click()">选择文件上传</UiButton></div>
      <small>仅支持格式：XLS，XLSX，大小不超过 50MB</small>
      <span v-if="selectedFile" class="invite-import__filename" role="status">{{ selectedFile.name }}</span>
    </div>
    <p v-if="errorMessage" class="invite-import__error" role="alert">{{ errorMessage }}</p>
    <template #footer>
      <div class="invite-import__actions">
        <UiButton variant="secondary" :disabled="uploading" @click="open = false">取消</UiButton>
        <UiButton variant="primary" :disabled="!selectedFile" :loading="uploading" @click="previewImport">确定</UiButton>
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
.invite-import__notice { margin-bottom: var(--spacing-2); }
.invite-import__notice :deep(.prompt-notice__text) { display: block; min-width: 0; margin-bottom: 0; padding-right: var(--spacing-4); }
.invite-import__download { padding-inline: var(--spacing-1); }
.invite-import__drop { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: var(--spacing-1); min-block-size: calc(var(--spacing-8) * 4 - var(--spacing-1)); padding: var(--spacing-6); box-sizing: border-box; border: var(--ui-control-border-width) dashed var(--performance-invite-border-color); border-radius: var(--radius-lg); color: var(--color-text-secondary); text-align: center; }
.invite-import__drop > .invite-import__icon-button { height: auto; }
.invite-import__file-icon { display: block; width: var(--spacing-8); height: var(--spacing-8); }
.invite-import__drop small, .invite-import__filename { width: 100%; overflow-wrap: anywhere; }
.invite-import__filename { margin-top: var(--spacing-2); color: var(--color-text-primary); }
.invite-import__error { margin: var(--spacing-3) 0 0; color: var(--performance-field-error-color); }
.invite-import__actions { display: flex; justify-content: flex-end; gap: var(--performance-dialog-footer-button-gap); }
</style>
