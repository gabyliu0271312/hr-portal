<template>
  <UiFullScreenModal :title="isEdit ? '编辑角色' : '新建角色'" :show-footer="false" @back="goBack">
    <template #actions>
      <PerformancePermissionButton
        :allowed="canSave"
        :op="isEdit ? 'U' : 'C'"
        variant="primary"
        aria-label="保存角色"
        :disabled="saving || loading"
        @click="save"
      >
        保存
      </PerformancePermissionButton>
    </template>

    <div class="role-create-content">
      <UiSurface class="role-form-card" radius="all" min-width="0" shadow>
        <PerformanceFormItem label="角色名称" input-id="performance-role-name" :required="!isEdit" :invalid="Boolean(nameError)" :error-message="nameError" error-id="performance-role-name-error" compact>
          <div class="role-control-line">
            <PerformanceTextField
              v-model="roleName"
              variant="feishu-input"
              input-id="performance-role-name"
              :invalid="Boolean(nameError)"
              :aria-describedby="nameError ? 'performance-role-name-error' : undefined"
              aria-label="角色名称"
              :disabled="isSystemRole"
            >
              <template #suffix><UiTag size="small" muted>中文</UiTag></template>
            </PerformanceTextField>
            <PerformanceTextButton v-if="!isSystemRole" aria-label="添加角色名称语言" @click="notifyLanguageUnavailable">
              <template #icon><AddOutlinedIcon /></template>
            </PerformanceTextButton>
          </div>
        </PerformanceFormItem>

        <PerformanceFormItem label="描述" input-id="performance-role-description" compact>
          <div class="role-control-line role-control-line--textarea">
            <PerformanceTextField
              v-model="description"
              type="textarea"
              textarea-size="tall"
              :maxlength="2000"
              show-count
              input-id="performance-role-description"
              aria-label="角色描述"
              :disabled="isSystemRole"
            >
              <template #suffix><UiTag variant="neutral-filled" size="small" muted>中文</UiTag></template>
            </PerformanceTextField>
            <PerformanceTextButton v-if="!isSystemRole" aria-label="添加角色描述语言" @click="notifyLanguageUnavailable">
              <template #icon><AddOutlinedIcon /></template>
            </PerformanceTextButton>
          </div>
        </PerformanceFormItem>
      </UiSurface>

      <PerformanceFunctionPermissionTree v-model="functionPermissionKeys" :disabled-keys="disabledPermissionKeys" />
    </div>
  </UiFullScreenModal>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { performanceApi, performanceRoleApi, type PerformanceRoleListItem } from '@/api/performance'
import AddOutlinedIcon from '@/components/performance/AddOutlinedIcon.vue'
import UiFullScreenModal from '@/components/ui/UiFullScreenModal.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import UiTag from '@/components/ui/UiTag.vue'
import PerformanceFormItem from '@/components/performance/PerformanceFormItem.vue'
import PerformanceFunctionPermissionTree from '@/components/performance/PerformanceFunctionPermissionTree.vue'
import PerformanceTextButton from '@/components/performance/PerformanceTextButton.vue'
import PerformanceTextField from '@/components/performance/PerformanceTextField.vue'
import PerformancePermissionButton from '@/components/performance/PerformancePermissionButton.vue'

const router = useRouter()
const route = useRoute()
const roleId = computed(() => Number(route.params.roleId))
const isEdit = computed(() => Number.isInteger(roleId.value) && roleId.value > 0)
const roleName = ref('')
const description = ref('')
const functionPermissionKeys = ref<string[]>([])
const disabledPermissionKeys = ref<string[]>([])
const isSystemRole = ref(false)
const nameError = ref('')
const saving = ref(false)
const loading = ref(false)

const BACKEND_KEYS = [
  'performance.backend.cycles-projects',
  'performance.backend.people-groups.cycle',
  'performance.backend.people-groups.project',
  'performance.backend.metrics',
  'performance.backend.metric-templates',
  'performance.backend.templates',
  'performance.backend.evaluation-questions',
  'performance.backend.permissions',
  'performance.backend.subject-visibility',
  'performance.backend.system',
]
const FRONTEND_KEYS = [
  'performance.frontend.progress',
  'performance.frontend.result-open',
  'performance.frontend.data-view',
  'performance.frontend.export-members',
  'performance.frontend.export-details',
  'performance.frontend.manage-evaluatees',
  'performance.frontend.manage-reviewers-360',
  'performance.frontend.authorize-evaluation-tasks',
  'performance.frontend.authorize-calibration-tasks',
]
const ALL_KEYS = [...BACKEND_KEYS, ...FRONTEND_KEYS]

function rolePermissionPolicy(role: PerformanceRoleListItem) {
  if (!role.is_system) return { selected: role.function_permission_keys || [], disabled: [] }
  if (role.code === 'performance.hrbp') return { selected: role.function_permission_keys || [], disabled: BACKEND_KEYS }
  if (role.code === 'performance.project_admin') return {
    selected: role.function_permission_keys || [],
    disabled: BACKEND_KEYS.filter(key => key !== 'performance.backend.people-groups.project'),
  }
  if (role.code === 'performance.admin') return { selected: role.function_permission_keys || [], disabled: BACKEND_KEYS }
  return { selected: role.function_permission_keys || [], disabled: ALL_KEYS }
}

const canSave = ref(false)

async function loadRole() {
  loading.value = true
  try {
    const context = await performanceApi.getAccessContext()
    if (!context.permission_codes.includes('performance.authorization.manage')) return
    if (!isEdit.value) {
      canSave.value = true
      return
    }
    const role = await performanceRoleApi.get(roleId.value)
    canSave.value = true
    roleName.value = role.name
    description.value = role.description || ''
    isSystemRole.value = role.is_system
    const policy = rolePermissionPolicy(role)
    functionPermissionKeys.value = policy.selected
    disabledPermissionKeys.value = policy.disabled
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || '角色加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(() => { void loadRole() })

function goBack() {
  return router.push(isEdit.value && route.query.returnTo === 'detail'
    ? { name: 'PerformancePermissionRoleDetail', params: { roleId: roleId.value }, query: { tab: route.query.tab, listPage: route.query.listPage, listPageSize: route.query.listPageSize } }
    : { name: 'PerformancePermissionRoles' })
}

function notifyLanguageUnavailable() {
  ElMessage.info('多语言配置将在后续任务接入')
}

async function save() {
  if (!canSave.value) return
  const name = roleName.value.trim()
  if (!name) {
    nameError.value = '角色名称不能为空'
    return
  }

  nameError.value = ''
  saving.value = true
  try {
    const payload = {
      name,
      description: description.value.trim() || null,
      function_permission_keys: functionPermissionKeys.value,
    }
    if (isEdit.value) {
      await performanceRoleApi.update(roleId.value, payload)
      ElMessage.success('角色更新成功')
    } else {
      await performanceRoleApi.create(payload)
      ElMessage.success('角色创建成功')
    }
    await goBack()
  } catch (error: any) {
    ElMessage.error(error?.response?.data?.detail || (isEdit.value ? '角色更新失败' : '角色创建失败'))
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.role-create-content { display: flex; min-width: 0; flex: 1 1 auto; flex-direction: column; align-items: center; gap: var(--spacing-4); padding: var(--spacing-7) var(--spacing-4); }
.role-form-card { width: min(100%, var(--performance-form-surface-width)); display: grid; gap: var(--spacing-5); }
.role-control-line { display: flex; min-width: 0; align-items: center; gap: var(--spacing-1); }
.role-control-line--textarea { align-items: flex-start; }
</style>
