<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { hasCompleteScopeRule, performanceFocusGroupApi, toFeishuScopes } from '@/api/performance'
import type { PerformanceAudienceGroup, PerformanceFocusGroupOptions, PerformanceHrbpOrganizationNode } from '@/api/performance'
import PerformanceDialogShell from '../PerformanceDialogShell.vue'
import PerformanceAudienceRuleEditor from '../PerformanceAudienceRuleEditor.vue'
import PerformanceScopeCount from '../PerformanceScopeCount.vue'
import UiButton from '@/components/ui/UiButton.vue'
import type { PerformanceSearchSelectOption } from '../PerformanceSearchSelect.vue'

const props = defineProps<{
  modelValue: boolean
  cycleId: number | null
  groupId: number | null
}>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  added: []
}>()

const allowedScopeFields = ['department', 'employee', 'employee_type', 'directLeader', 'superior', 'hire_date', 'employment_status', 'departure_date', 'job_family', 'position_level'] as const

const options = ref<PerformanceFocusGroupOptions | null>(null)
const loadingOptions = ref(false)
const scopeError = ref('')
/** 提交校验失败时置真，触发规则编辑器行内必填红框；规则补全后自动消除 */
const highlightInvalid = ref(false)
const scopeGroups = ref<PerformanceAudienceGroup[]>([{ conditions: [{ field: 'department', operator: 'include', values: [] }] }])
const rulePersonOptions = ref<PerformanceSearchSelectOption[]>([])
const saving = ref(false)
let optionsVersion = 0
let peopleSearchVersion = 0
let submitVersion = 0
let searchTimer: ReturnType<typeof setTimeout> | undefined

const organizationTree = computed<PerformanceHrbpOrganizationNode[]>(() => options.value?.organization_tree || [])
const employeeTypeOptions = computed(() => options.value?.employee_types || [])
/** 统计触发：只要至少一组规则完整就计数（中间态空组不阻断，组 1 计数仍显示） */
const scopeCountEnabled = computed(() => hasCompleteScopeRule(scopeGroups.value))
const valid = computed(() => scopeCountEnabled.value && scopeGroups.value.every(group => group.conditions.length > 0 && group.conditions.every(condition => condition.field && condition.values.length > 0)))

watch([() => props.modelValue, () => props.cycleId, () => props.groupId], ([visible, cycleId], previous) => {
  submitVersion += 1
  optionsVersion += 1
  peopleSearchVersion += 1
  if (searchTimer) clearTimeout(searchTimer)
  saving.value = false
  loadingOptions.value = false
  rulePersonOptions.value = []
  if (cycleId !== previous?.[1]) options.value = null
  if (!visible) return
  scopeGroups.value = [{ conditions: [{ field: 'department', operator: 'include', values: [] }] }]
  scopeError.value = ''
  highlightInvalid.value = false
  if (cycleId) void loadOptions()
}, { immediate: true })

async function loadOptions() {
  const { cycleId } = props
  if (!props.modelValue || !cycleId || options.value || loadingOptions.value) return
  const version = ++optionsVersion
  loadingOptions.value = true
  scopeError.value = ''
  try {
    const result = await performanceFocusGroupApi.options(cycleId)
    if (version === optionsVersion) options.value = result
  } catch (error: any) {
    if (version === optionsVersion) scopeError.value = error?.response?.data?.detail || '人员范围选项加载失败'
  } finally {
    if (version === optionsVersion) loadingOptions.value = false
  }
}

function searchPeople(keyword: string) {
  const query = keyword.trim()
  const { cycleId } = props
  const version = ++peopleSearchVersion
  if (searchTimer) clearTimeout(searchTimer)
  rulePersonOptions.value = []
  if (!query || !cycleId || !props.modelValue) return
  searchTimer = setTimeout(async () => {
    try {
      const result = await performanceFocusGroupApi.searchPeople(cycleId, query)
      if (version !== peopleSearchVersion) return
      rulePersonOptions.value = result.map(person => ({ value: person.value, label: person.label, subLabel: person.sub_label || undefined }))
    } catch {
      if (version === peopleSearchVersion) rulePersonOptions.value = []
    }
  }, 300)
}

async function submit() {
  const { cycleId, groupId } = props
  if (!cycleId || !groupId || saving.value) return
  if (!valid.value) {
    highlightInvalid.value = true
    return
  }
  const version = ++submitVersion
  const isCurrent = () => version === submitVersion && props.modelValue && props.cycleId === cycleId && props.groupId === groupId
  const payload = { scopes: toFeishuScopes(scopeGroups.value), user_group_id: '', member_group_id: groupId }
  saving.value = true
  try {
    let result = await performanceFocusGroupApi.resolveScope(cycleId, payload, '-1')
    const taskId = result.task_id
    for (let attempt = 0; taskId && result.status === 1 && attempt < 40 && isCurrent(); attempt += 1) {
      await new Promise(resolve => setTimeout(resolve, 500))
      if (!isCurrent()) return
      result = await performanceFocusGroupApi.resolveScope(cycleId, payload, taskId)
    }
    if (!isCurrent()) return
    if (result.status !== 2) throw new Error(result.error || (taskId && result.status === 1 ? '人员范围解析超时，请重试' : '人员范围解析失败，请重试'))
    const selected = result.selected ?? result.scopes?.[0]?.selected
    if (!selected) throw new Error('未取得人员范围解析结果，请重试')
    if (!selected.length) {
      ElMessage.warning('没有符合条件的人员')
      return
    }
    const { added_count } = await performanceFocusGroupApi.addMembers(cycleId, groupId, selected)
    if (!isCurrent()) return
    if (!added_count) {
      ElMessage.warning('符合条件的人员已在组内，无需重复添加')
      return
    }
    emit('added')
    emit('update:modelValue', false)
    ElMessage.success('添加成功')
  } catch (error: any) {
    if (isCurrent()) ElMessage.error(error?.response?.data?.detail || error?.message || '添加失败，请稍后重试')
  } finally {
    if (version === submitVersion) saving.value = false
  }
}

onBeforeUnmount(() => {
  submitVersion += 1
  optionsVersion += 1
  peopleSearchVersion += 1
  if (searchTimer) clearTimeout(searchTimer)
})
</script>

<template>
  <PerformanceDialogShell :model-value="modelValue" title="添加人员范围" width="var(--performance-dialog-md-width)" :loading="saving" @update:model-value="emit('update:modelValue', $event)">
    <template #description>按规则选择用户添加到人员组中，人员范围不支持动态更新。</template>

    <div class="focus-group-member-add-scope">
      <p class="focus-group-member-add-label">
        适用范围<span class="focus-group-member-add-required">*</span>
      </p>
      <p v-if="scopeError" class="focus-group-member-add-error" role="alert">{{ scopeError }}</p>
      <PerformanceScopeCount :cycle-id="cycleId" :member-group-id="groupId" :groups="scopeGroups" :enabled="scopeCountEnabled" title="人员列表">
        <template #default="{ counts, open }">
          <PerformanceAudienceRuleEditor
            v-model="scopeGroups"
            scope-mode
            :show-scope-heading="false"
            :highlight-invalid="highlightInvalid"
            :allowed-fields="[...allowedScopeFields]"
            :organization-tree="organizationTree"
            :remote-person-options="rulePersonOptions"
            :leader-options="options?.role_people"
            :employee-type-options="employeeTypeOptions"
            :snapshot-options="options || undefined"
            group-title-pattern="条件组 {index}"
            :loading="loadingOptions"
            :disabled="saving"
            @open-options="loadOptions"
            @search-people="searchPeople"
          >
            <template #group-heading-extra="{ index }">
              <button
                type="button"
                class="focus-group-member-add-group-count"
                @click="open(index)"
              >
                <span class="focus-group-member-add-group-count__label">同时满足以下条件：</span><span class="focus-group-member-add-group-count__num" :class="{ 'focus-group-member-add-group-count__num--active': counts[index] > 0 }">{{ counts[index] ?? 0 }}</span><span class="focus-group-member-add-group-count__label"> 人</span>
              </button>
            </template>
          </PerformanceAudienceRuleEditor>
        </template>
      </PerformanceScopeCount>
    </div>

    <template #footer>
      <div class="focus-group-member-add-footer">
        <UiButton variant="secondary" :disabled="saving" @click="emit('update:modelValue', false)">取消</UiButton>
        <UiButton variant="primary" :loading="saving" :disabled="saving" @click="submit">确定</UiButton>
      </div>
    </template>
  </PerformanceDialogShell>
</template>

<style scoped>
.focus-group-member-add-scope { display: flex; flex-direction: column; gap: var(--spacing-2); }
.focus-group-member-add-label { margin: 0; color: var(--color-text-primary); font: var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
.focus-group-member-add-required { margin-left: calc(var(--spacing-1) / 2); color: var(--performance-field-error-color); }
.focus-group-member-add-error { margin: 0; color: var(--performance-field-error-color); font-size: var(--performance-field-error-font-size); line-height: var(--performance-field-error-line-height); }
.focus-group-member-add-group-count {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--color-text-secondary);
  font: var(--font-weight-normal) var(--font-size-sm)/var(--performance-input-line-height) var(--font-sans);
  cursor: default;
}
.focus-group-member-add-group-count__num {
  color: var(--performance-button-link-disabled-color);
}
.focus-group-member-add-group-count__num--active {
  color: var(--color-primary-hover);
  cursor: pointer;
}
.focus-group-member-add-footer { display: flex; justify-content: flex-end; gap: var(--performance-dialog-footer-gap); }
.focus-group-member-add-footer .performance-button { min-width: var(--performance-button-min-width); }
</style>
