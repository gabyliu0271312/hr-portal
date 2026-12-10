<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { performanceFocusGroupApi, type PerformanceManagementScope } from '@/api/performance'
import type { PerformanceSearchSelectOption } from '@/components/performance/PerformanceSearchSelect.vue'
import PerformanceDialogShell from '@/components/performance/PerformanceDialogShell.vue'
import PerformancePersonSelect from '@/components/performance/PerformancePersonSelect.vue'
import UiButton from '@/components/ui/UiButton.vue'

const props = defineProps<{
  modelValue: boolean
  cycleId: number | null
  groupId: number | null
  scope: PerformanceManagementScope
}>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  added: []
}>()

const people = ref<PerformanceSearchSelectOption[]>([])
const selected = ref<string[]>([])
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const SEARCH_DEBOUNCE_MS = 250
let searchTimer: ReturnType<typeof setTimeout> | undefined
let searchVersion = 0
let dialogVersion = 0

function resetSearch() {
  clearTimeout(searchTimer)
  searchVersion += 1
  people.value = []
  loading.value = false
}

watch(() => [props.modelValue, props.cycleId, props.groupId, props.scope.management_role, props.scope.project_id], () => {
  dialogVersion += 1
  resetSearch()
  selected.value = []
  error.value = ''
})
onBeforeUnmount(() => { resetSearch(); dialogVersion += 1 })

function searchPeople(keyword: string) {
  const { cycleId, groupId } = props
  const query = keyword.trim()
  resetSearch()
  if (!props.modelValue || !cycleId || groupId == null || !query || saving.value) return
  const request = searchVersion
  error.value = ''
  loading.value = true
  searchTimer = setTimeout(() => void loadPeople(cycleId, groupId, query, request), SEARCH_DEBOUNCE_MS)
}

async function loadPeople(cycleId: number, groupId: number, keyword: string, request: number) {
  try {
    const result = await performanceFocusGroupApi.searchMemberCandidates(cycleId, groupId, keyword, props.scope)
    if (request !== searchVersion) return
    people.value = result.map(person => ({
      value: person.value, label: person.label, subLabel: person.sub_label || undefined,
      showAvatar: true, avatar_url: person.avatar_url, avatar_fallback_text: person.avatar_fallback_text,
    }))
  } catch {
    if (request === searchVersion) error.value = '搜索人员失败，请重试'
  } finally {
    if (request === searchVersion) loading.value = false
  }
}

async function save() {
  const { cycleId, groupId } = props
  if (!props.modelValue || !cycleId || groupId == null || !selected.value.length || saving.value) return
  const version = dialogVersion
  saving.value = true
  resetSearch()
  error.value = ''
  try {
    const { added_count } = await performanceFocusGroupApi.addMembers(cycleId, groupId, selected.value, props.scope)
    if (version !== dialogVersion) return
    if (!added_count) {
      error.value = '所选人员已在组内，无需重复添加'
      return
    }
    emit('added')
    emit('update:modelValue', false)
    ElMessage.success('添加成功')
  } catch (e: any) {
    if (version === dialogVersion) error.value = e?.response?.data?.detail || '添加失败，请稍后重试'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <PerformanceDialogShell :model-value="modelValue" title="添加人员" width="var(--performance-dialog-wide-width)" :loading="saving" @update:model-value="emit('update:modelValue', $event)">
    <div class="front-fg-add">
      <p class="front-fg-add__label">选择人员<span class="front-fg-add__required">*</span></p>
      <p v-if="error" class="front-fg-add__error" role="alert">{{ error }}</p>
      <PerformancePersonSelect
        v-model="selected"
        :options="people"
        open-on-search
        options-source="remote"
        multiple
        remote-search
        aria-label="选择人员"
        placeholder="请输入姓名"
        :disabled="saving"
        :loading="loading"
        @search="searchPeople"
        @close="resetSearch"
      />
    </div>
    <template #footer>
      <div class="front-fg-add__footer">
        <UiButton variant="secondary" :disabled="saving" @click="emit('update:modelValue', false)">取消</UiButton>
        <UiButton variant="primary" :loading="saving" :disabled="saving || !selected.length" @click="save">确定</UiButton>
      </div>
    </template>
  </PerformanceDialogShell>
</template>

<style scoped>
.front-fg-add { display: flex; flex-direction: column; gap: var(--spacing-2); }
.front-fg-add__label { margin: 0; color: var(--color-text-primary); font: 400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
.front-fg-add__required { margin-left: var(--performance-required-mark-gap); color: var(--performance-field-error-color); }
.front-fg-add__error { margin: 0; color: var(--performance-field-error-color); font-size: var(--performance-field-error-font-size); line-height: var(--performance-field-error-line-height); }
.front-fg-add__footer { display: flex; justify-content: flex-end; gap: var(--performance-dialog-footer-gap); }
.front-fg-add__footer .performance-button { min-width: var(--performance-button-min-width); }
</style>
