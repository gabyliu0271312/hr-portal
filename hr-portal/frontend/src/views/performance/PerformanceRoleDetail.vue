<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { performanceRoleApi, type PerformanceRoleListItem } from '@/api/performance'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceConfirmDialog from '@/components/performance/PerformanceConfirmDialog.vue'
import PerformanceLineTabs from '@/components/performance/PerformanceLineTabs.vue'
import PerformanceRoleAuthorizationPanel from '@/components/performance/PerformanceRoleAuthorizationPanel.vue'
import PerformanceRoleDetailHeader from '@/components/performance/PerformanceRoleDetailHeader.vue'
import PerformanceRoleDetailInfo from '@/components/performance/PerformanceRoleDetailInfo.vue'

const route = useRoute()
const router = useRouter()
const roleId = computed(() => Number(route.params.roleId))
const role = ref<PerformanceRoleListItem | null>(null)
const loading = ref(false)
const loadError = ref('')
const rolePending = ref(false)
const deleteOpen = ref(false)
const deleteError = ref('')
let version = 0
const allowRules = computed(() => Boolean(role.value && !role.value.is_system && !['performance.admin', 'performance.hrbp', 'performance.project_admin', 'performance.super_admin'].includes(role.value.code)))
const allowAuthorization = computed(() => allowRules.value || role.value?.code === 'performance.admin')
const tabs = computed(() => [
  { key: 'info', label: '角色信息' },
  ...(allowAuthorization.value ? [{ key: 'authorization', label: '授权详情' }] : []),
])
const activeTab = computed(() => route.query.tab === 'authorization' && allowAuthorization.value ? 'authorization' : 'info')

function errorMessage(error: unknown, fallback: string) {
  return (error as { response?: { data?: { detail?: string } } })?.response?.data?.detail || fallback
}
async function loadRole() {
  const current = ++version
  const id = roleId.value
  role.value = null
  loadError.value = ''
  loading.value = true
  try {
    if (!Number.isSafeInteger(id) || id < 1) throw new Error()
    const result = await performanceRoleApi.get(id)
    if (current !== version) return
    if (result.role_type !== 'MANAGEMENT') { loadError.value = '该角色没有管理角色详情'; return }
    role.value = result
  } catch (error) {
    if (current === version) loadError.value = errorMessage(error, '角色加载失败')
  } finally {
    if (current === version) loading.value = false
  }
}
watch(roleId, () => { deleteOpen.value = false; deleteError.value = ''; void loadRole() }, { immediate: true })

function switchTab(tab: string) {
  void router.replace({ query: { ...route.query, tab: tab === 'authorization' ? tab : undefined } })
}
function back() {
  void router.push({ name: 'PerformancePermissionRoles', query: { page: route.query.listPage, pageSize: route.query.listPageSize } })
}
function edit() {
  if (!role.value) return
  void router.push({ name: 'PerformancePermissionRoleEdit', params: { roleId: role.value.id }, query: { ...route.query, returnTo: 'detail' } })
}
async function toggleStatus() {
  const current = role.value
  if (!current || current.is_system || rolePending.value) return
  rolePending.value = true
  try {
    const result = await performanceRoleApi.updateStatus(current.id, !current.is_active)
    if (role.value?.id === current.id) role.value = result
    ElMessage.success(result.is_active ? '角色已启用' : '角色已停用')
  } catch (error) {
    ElMessage.error(errorMessage(error, '角色状态更新失败'))
  } finally {
    rolePending.value = false
  }
}
function openDelete() {
  if (!role.value || role.value.is_system || role.value.is_active || rolePending.value) return
  deleteError.value = ''
  deleteOpen.value = true
}
async function confirmDelete() {
  const current = role.value
  if (!deleteOpen.value || !current || current.is_system || current.is_active || rolePending.value) return
  rolePending.value = true
  try {
    await performanceRoleApi.remove(current.id)
    if (role.value?.id !== current.id) return
    deleteOpen.value = false
    ElMessage.success('角色已删除')
    back()
  } catch (error) {
    if (role.value?.id === current.id) deleteError.value = errorMessage(error, '角色删除失败')
  } finally {
    rolePending.value = false
  }
}
</script>

<template>
  <section class="role-detail">
    <PerformanceRoleDetailHeader :role="role" :pending="rolePending" @back="back" @edit="edit" @status="toggleStatus" @remove="openDelete" />
    <p v-if="loading" class="role-detail-state" role="status">正在加载角色</p>
    <p v-else-if="loadError" class="role-detail-state" role="alert">{{ loadError }} <UiButton variant="link" @click="loadRole">重试</UiButton></p>
    <PerformanceLineTabs v-else-if="role" :tabs="tabs" :model-value="activeTab" label="角色详情" role-detail @update:model-value="switchTab">
      <PerformanceRoleAuthorizationPanel v-if="activeTab === 'authorization'" :key="role.id" :role="role" :allow-rules="allowRules" />
      <PerformanceRoleDetailInfo v-else :role="role" @edit="edit" />
    </PerformanceLineTabs>
    <PerformanceConfirmDialog v-model="deleteOpen" appearance="role-delete" message="确定删除吗?" description="删除后，该角色将从角色管理页面移除。" :loading="rolePending" :error-message="deleteError" @confirm="confirmDelete" />
  </section>
</template>

<style scoped>
.role-detail { display: grid; min-width: 0; }
.role-detail-state { margin: 0; padding: var(--spacing-4); color: var(--performance-text-secondary); }
</style>
