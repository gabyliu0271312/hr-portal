<template>
  <PerformanceAuthRuleDialog v-if="mode === 'rules'" :model-value="modelValue" :rule="rule" :locked-role="lockedRole" @update:model-value="emit('update:modelValue', $event)" @saved="emit('saved')" />
  <UiFullScreenModal v-else-if="modelValue" :title="authorization ? '编辑授权' : '添加授权'" :show-footer="false" modal :aria-label="authorization ? '编辑授权' : '添加授权'" @back="close(false)">
    <template #actions><UiButton variant="primary" :disabled="loading || loadFailed" :loading="saving" @click="save">保存</UiButton></template>
    <form class="authorization-form" @submit.prevent="save">
      <UiSurface class="authorization-surface" radius="all" shadow min-width="0">
        <PerformanceFormItem label="选择用户" required compact global-label :invalid="userRequired" error-message="请选择用户">
          <PerformancePersonSelect :model-value="userId" :options="people" @update:model-value="selectUser" open-on-search options-source="remote" aria-label="选择用户" :aria-invalid="userRequired" placeholder="请选择授权用户" :disabled="saving || Boolean(authorization)" :loading="searching" :empty-text="searchFailed ? '人员搜索失败，请重新输入' : undefined" keep-selected-on-search inline-popup tag-shape="round" @search="searchPeople" @close="closePeopleSearch">
            <template v-if="nextPeopleOffset !== null" #footer><UiButton variant="text" :disabled="searching" @click="loadMorePeople">{{ searchFailed ? '重试加载更多' : '加载更多' }}</UiButton></template>
          </PerformancePersonSelect>
        </PerformanceFormItem>
        <PerformanceFormItem label="授权角色" required compact global-label :invalid="roleRequired" :hint="authorization?.subject_type === 'PORTAL_USER' && !lockedRole ? '旧 Portal 授权只可移除角色，新增请选择绩效员工。' : undefined" error-message="请选择至少一个授权角色">
          <PerformanceSearchSelect v-model="roleIds" :options="roles" aria-label="授权角色" :aria-invalid="roleRequired" placeholder="请选择授权角色" multiple inline-popup :disabled="Boolean(lockedRole) || loading || saving || loadFailed" :tag-closable="!lockedRole" />
        </PerformanceFormItem>
        <p v-if="error" class="authorization-error" role="alert">{{ error }} <UiButton v-if="loadFailed" variant="text" @click="loadRoles">重试</UiButton></p>
      </UiSurface>
    </form>
  </UiFullScreenModal>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { performanceUserAuthorizationApi, type PerformanceAuthRule, type PerformanceRoleListItem, type PerformanceUserAuthorization, type PerformanceUserAuthorizationOptions } from '@/api/performance'
import PerformanceAuthRuleDialog from './PerformanceAuthRuleDialog.vue'
import PerformanceFormItem from './PerformanceFormItem.vue'
import PerformancePersonSelect from './PerformancePersonSelect.vue'
import PerformanceSearchSelect, { type PerformanceSearchSelectOption } from './PerformanceSearchSelect.vue'
import UiButton from '../ui/UiButton.vue'
import UiFullScreenModal from '../ui/UiFullScreenModal.vue'
import UiSurface from '../ui/UiSurface.vue'

type AuthorizationFormRecord = Omit<PerformanceUserAuthorization, 'revision'> & { revision?: string }
const props = defineProps<{ modelValue: boolean; mode: 'users' | 'rules'; authorization?: AuthorizationFormRecord | null; rule?: PerformanceAuthRule | null; lockedRole?: Pick<PerformanceRoleListItem, 'id' | 'name'> }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; saved: [] }>()
const userId = ref<string | string[] | null>(null)
const selectedEmployeeNo = ref<string>()
const roleIds = ref<string | string[] | null>([])
const people = ref<PerformanceSearchSelectOption[]>([])
const roleOptions = ref<PerformanceUserAuthorizationOptions['roles']>([])
const loading = ref(false)
const saving = ref(false)
const loadFailed = ref(false)
const searching = ref(false)
const searchFailed = ref(false)
const nextPeopleOffset = ref<number | null>(null)
let searchTerm = ''
const submitted = ref(false)
const error = ref('')
const userRequired = computed(() => submitted.value && !userId.value)
const roleRequired = computed(() => submitted.value && !roleIds.value?.length)
let loadVersion = 0
let searchVersion = 0
let searchTimer: ReturnType<typeof setTimeout> | undefined
const roles = computed(() => {
  if (props.lockedRole) return [{ value: String(props.lockedRole.id), label: props.lockedRole.name }]
  const legacy = props.authorization && props.authorization.subject_type !== 'EMPLOYEE'
  const available = roleOptions.value.map(role => ({ value: String(role.id), label: role.name, disabled: !role.assignable || Boolean(legacy && !props.authorization?.role_ids.includes(role.id)) }))
  for (const role of props.authorization?.roles ?? []) {
    if (!available.some(option => option.value === String(role.id))) available.push({ value: String(role.id), label: `${role.name}（已停用或不可用，请移除）`, disabled: true })
  }
  return available
})
async function loadRoles() {
  const current = ++loadVersion
  loading.value = true
  loadFailed.value = false
  error.value = ''
  try {
    const result = await performanceUserAuthorizationApi.options()
    if (current === loadVersion) roleOptions.value = result.roles
  } catch (e: any) {
    if (current === loadVersion) { error.value = e?.response?.data?.detail || '授权角色加载失败'; loadFailed.value = true }
  } finally {
    if (current === loadVersion) loading.value = false
  }
}
function resetPeopleSearch() {
  ++searchVersion
  clearTimeout(searchTimer)
  searching.value = false
  searchFailed.value = false
  nextPeopleOffset.value = null
}
function closePeopleSearch() {
  const selected = people.value.find(person => person.value === userId.value)
  resetPeopleSearch()
  people.value = selected ? [selected] : []
}
function personOption(value: string, person: Pick<PerformanceUserAuthorization, 'display_name' | 'employee_no' | 'avatar_url' | 'avatar_fallback_text'>): PerformanceSearchSelectOption {
  const { display_name, employee_no, avatar_url, avatar_fallback_text } = person
  return { value, label: display_name, subLabel: employee_no, avatar_url, avatar_fallback_text, showAvatar: true }
}
async function fetchPeople(offset: number) {
  const current = searchVersion
  searchFailed.value = false
  searching.value = true
  try {
    const result = offset ? await performanceUserAuthorizationApi.options(searchTerm, offset) : await performanceUserAuthorizationApi.options(searchTerm)
    if (current !== searchVersion) return
    const found = result.users.map(person => personOption(person.value, person))
    people.value = offset ? [...new Map([...people.value, ...found].map(person => [person.value, person])).values()] : found
    nextPeopleOffset.value = result.next_offset ?? null
  } catch {
    if (current === searchVersion) searchFailed.value = true
  } finally {
    if (current === searchVersion) searching.value = false
  }
}
function searchPeople(keyword: string) {
  closePeopleSearch()
  searchTerm = keyword.trim()
  if (!searchTerm || !props.modelValue || props.authorization || saving.value) return
  searching.value = true
  searchTimer = setTimeout(() => void fetchPeople(0), 300)
}
function loadMorePeople() {
  if (!searching.value && nextPeopleOffset.value !== null) void fetchPeople(nextPeopleOffset.value)
}
function selectUser(value: string | string[] | null) {
  userId.value = value
  selectedEmployeeNo.value = people.value.find(person => person.value === value)?.subLabel
}

async function save() {
  if (saving.value || loading.value || loadFailed.value) return
  submitted.value = true
  error.value = ''
  if (typeof userId.value !== 'string' || !userId.value || !Array.isArray(roleIds.value) || !roleIds.value.length) return
  if (props.lockedRole && props.authorization) { close(false); return }
  if (!props.lockedRole && roleIds.value.some(id => !roleOptions.value.some(role => String(role.id) === id && role.assignable))) { error.value = '请移除已停用或不可用的角色'; return }
  if (props.authorization && !props.authorization.revision) { error.value = '请刷新列表后重新编辑'; return }
  saving.value = true
  try {
    const subjectType = props.authorization ? props.authorization.subject_type ?? 'PORTAL_USER' : 'EMPLOYEE'
    await performanceUserAuthorizationApi.save(Number(userId.value), props.lockedRole ? [props.lockedRole.id] : roleIds.value.map(Number), props.authorization?.revision, subjectType, subjectType === 'EMPLOYEE' ? selectedEmployeeNo.value : undefined)
    emit('saved')
    emit('update:modelValue', false)
  } catch (e: any) {
    error.value = e?.response?.data?.detail || '授权保存失败'
  } finally {
    saving.value = false
  }
}
function close(value: boolean) { if (!saving.value) emit('update:modelValue', value) }
watch(() => [props.modelValue, props.mode, props.authorization, props.lockedRole] as const, () => {
  ++loadVersion
  resetPeopleSearch()
  error.value = ''
  submitted.value = false
  loading.value = false
  loadFailed.value = false
  roleOptions.value = []
  const authorization = props.authorization
  userId.value = authorization ? String(authorization.user_id) : null
  selectedEmployeeNo.value = authorization?.employee_no
  people.value = authorization ? [personOption(String(authorization.user_id), authorization)] : []
  roleIds.value = props.lockedRole ? [String(props.lockedRole.id)] : authorization?.role_ids.map(String) ?? []
  if (props.modelValue && props.mode === 'users' && !props.lockedRole) void loadRoles()
}, { immediate: true })
onBeforeUnmount(() => { ++loadVersion; resetPeopleSearch() })
</script>

<style scoped>
.authorization-form { box-sizing: border-box; width: 100%; min-width: 0; padding: var(--performance-form-surface-page-gap); }
.authorization-surface { display: flex; flex-direction: column; gap: var(--spacing-5); width: min(100%, var(--performance-form-surface-width)); margin-inline: auto; }
.authorization-error { margin: 0; color: var(--performance-field-error-color); }
</style>
