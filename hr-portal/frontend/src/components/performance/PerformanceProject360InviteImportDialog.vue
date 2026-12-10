<template>
  <PerformanceDialogShell v-model="open" title="导入" :loading="uploading">
    <PerformancePromptNotice class="invite-import__notice" type="info" multiline>请先<UiButton class="invite-import__download" variant="link" :disabled="uploading || downloading" @click="downloadTemplate">下载模板</UiButton>,填写被评估人和360°评估人后上传,上传后将全量替换原导入数据</PerformancePromptNotice>
    <PerformanceSpreadsheetDropzone
      ref="dropzone"
      class="invite-import__drop"
      accept=".xls,.xlsx"
      label="上传默认邀请名单"
      icon-label="选择默认邀请名单文件"
      lead="拖拽文件至此，或"
      hint="仅支持格式：XLS，XLSX，大小不超过 50MB"
      text-variant="text"
      :filename="selectedFile?.name"
      :disabled="uploading"
      @select="selectFile"
    />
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
import { downloadBlob } from '@/utils/downloadBlob'
import UiButton from '../ui/UiButton.vue'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'
import PerformanceSpreadsheetDropzone from './PerformanceSpreadsheetDropzone.vue'

const props = defineProps<{ modelValue: boolean; projectId: number }>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  preview: [items: PerformanceProjectDefaultInvitePair[]]
}>()

const maxFileSize = 50 * 1024 * 1024
const open = computed({ get: () => props.modelValue, set: value => emit('update:modelValue', value) })
const dropzone = ref<InstanceType<typeof PerformanceSpreadsheetDropzone>>()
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

function selectFile(files: FileList) {
  if (uploading.value || !files.length) return
  selectedFile.value = null
  errorMessage.value = ''
  const file = files[0]
  if (files.length !== 1) errorMessage.value = '每次只能上传一个文件'
  else if (!/\.xlsx?$/i.test(file.name)) errorMessage.value = '请选择 .xls 或 .xlsx 文件'
  else if (file.size > maxFileSize) errorMessage.value = '文件大小不能超过 50 MB'
  else if (!file.size) errorMessage.value = '请选择非空文件'
  else selectedFile.value = file
}

async function downloadTemplate() {
  if (downloading.value || uploading.value) return
  downloading.value = true
  errorMessage.value = ''
  try {
    const blob = await performanceProjectApi.downloadDefaultInviteTemplate(props.projectId)
    if (props.modelValue) downloadBlob(blob, '360°默认邀请名单模板.xlsx')
  } catch {
    errorMessage.value = '模板下载失败，请稍后重试'
  } finally {
    downloading.value = false
  }
}

async function previewImport() {
  if (!selectedFile.value || uploading.value) return
  const panel: HTMLElement | null | undefined = dropzone.value?.$el.closest('[role="dialog"]')
  panel?.focus()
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
.invite-import__drop { --performance-file-drop-icon-size: var(--spacing-8); min-block-size: calc(var(--spacing-8) * 4 - var(--spacing-1)); padding: var(--spacing-6); border-color: var(--performance-invite-border-color); color: var(--color-text-secondary); }
.invite-import__error { margin: var(--spacing-3) 0 0; color: var(--performance-field-error-color); }
.invite-import__actions { display: flex; justify-content: flex-end; gap: var(--performance-dialog-footer-button-gap); }
</style>
