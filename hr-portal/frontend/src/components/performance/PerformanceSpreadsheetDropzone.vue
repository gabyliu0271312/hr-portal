<script setup lang="ts">
import { ref } from 'vue'
import UiButton from '@/components/ui/UiButton.vue'

const props = withDefaults(defineProps<{
  accept: string
  label: string
  hint: string
  lead?: string
  iconLabel: string
  textVariant?: 'link' | 'text'
  filename?: string
  disabled?: boolean
}>(), {
  lead: '将文件拖拽至此区域或', textVariant: 'link', filename: '', disabled: false,
})
const emit = defineEmits<{ select: [files: FileList] }>()
const input = ref<HTMLInputElement>()

function select(files: FileList | null | undefined) {
  if (!props.disabled && files?.length) emit('select', files)
}
function onChange(event: Event) {
  const field = event.target as HTMLInputElement
  select(field.files)
  field.value = ''
}
</script>

<template>
  <div class="file-dropzone" @dragover.prevent @drop.prevent="select($event.dataTransfer?.files)">
    <input ref="input" type="file" :accept="accept" :aria-label="label" hidden :disabled="disabled" @change="onChange" />
    <UiButton class="file-dropzone__choose-icon" variant="link" :aria-label="iconLabel" :disabled="disabled" @click="input?.click()">
      <svg class="file-dropzone__icon" viewBox="0 0 24 24" fill="none" data-icon="FileAddColorful" aria-hidden="true">
        <path fill="var(--performance-primary-bright)" d="M3 3a2 2 0 0 1 2-2h9.586a1 1 0 0 1 .707.293l5.414 5.414a1 1 0 0 1 .293.707V21a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V3Z" />
        <path fill="var(--color-primary-hover)" d="M15 1.483a.2.2 0 0 1 .341-.142L20.66 6.66a.2.2 0 0 1-.142.341H17a2 2 0 0 1-2-2V1.483Z" />
        <path fill="var(--color-bg-card)" d="M12 9a.75.75 0 0 1 .75.75v3.5h3.5a.75.75 0 0 1 0 1.5h-3.5v3.5a.75.75 0 0 1-1.5 0v-3.5h-3.5a.75.75 0 0 1 0-1.5h3.5v-3.5A.75.75 0 0 1 12 9Z" />
      </svg>
    </UiButton>
    <div>{{ lead }} <UiButton :variant="textVariant" size="small" :disabled="disabled" @click="input?.click()">选择文件上传</UiButton></div>
    <small>{{ hint }}</small>
    <span v-if="filename" class="file-dropzone__filename" role="status">{{ filename }}</span>
  </div>
</template>

<style scoped>
.file-dropzone { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: var(--spacing-1); box-sizing: border-box; padding: var(--performance-file-drop-padding); border: var(--ui-control-border-width) dashed var(--performance-control-border); border-radius: var(--radius-lg); color: var(--color-text-primary); text-align: center; }
.file-dropzone:focus-within { border-color: var(--color-primary); }
.file-dropzone .file-dropzone__choose-icon { height: auto; padding: 0; margin-bottom: var(--spacing-2); }
.file-dropzone__icon { display: block; width: var(--performance-file-drop-icon-size); height: var(--performance-file-drop-icon-size); }
.file-dropzone small { color: var(--color-text-placeholder); font-size: inherit; }
.file-dropzone__filename { width: 100%; margin-top: var(--spacing-2); overflow-wrap: anywhere; }
</style>
