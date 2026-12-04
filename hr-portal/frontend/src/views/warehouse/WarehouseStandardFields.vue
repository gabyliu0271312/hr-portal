<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Plus } from '@element-plus/icons-vue'
import { useUserStore } from '@/stores/user'
import { useRoute } from 'vue-router'
import { masterDataApi, type EntityDefinition } from '@/api/masterData'
import PermissionButton from '@/components/PermissionButton.vue'
import { standardFieldsApi, type FieldGroup } from '@/api/standardFields'
import StandardFieldCatalogTable from '@/components/warehouse/StandardFieldCatalogTable.vue'
import StandardFieldDrawer from '@/components/warehouse/StandardFieldDrawer.vue'
import PageTitle from '@/components/common/PageTitle.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import UiListToolbar from '@/components/ui/UiListToolbar.vue'
import UiDialogShell from '@/components/ui/UiDialogShell.vue'
import PerformanceFilterButton from '@/components/performance/PerformanceFilterButton.vue'
import PerformanceLineTabs from '@/components/performance/PerformanceLineTabs.vue'
import UiButton from '@/components/ui/UiButton.vue'

const employeeGroups = new Set(['工作信息', '个人信息', '银行卡信息', '证件信息', '教育经历', '工作经历', '紧急联系人', '家庭成员', '合同信息', '资料附件'])
function domainFor(group: FieldGroup) {
  if (employeeGroups.has(group.name)) return 'employee'
  if (group.name === '组织信息' || group.name === '成本中心') return 'organization'
  if (group.name === '薪酬信息' || group.name === '分摊结果') return 'payroll'
  return 'other'
}

const menu = 'warehouse.standard_fields.catalog'
const userStore = useUserStore()
const route = useRoute()
const peopleSettings = computed(() => route.name === 'PeopleAdminFieldSettings')
const canView = computed(() => userStore.menus.some(item => item.code === menu))
const canEntityView = computed(() => userStore.menus.some(item => item.code === 'system.master_entities'))
const entities = ref<EntityDefinition[]>([])
const entityId = ref<number>()
const groups = ref<FieldGroup[]>([])
const groupId = ref('')
const domain = ref('employee')
const groupError = ref(false)
const groupsLoading = ref(false)
const sectionsMode = computed(() => peopleSettings.value && domain.value !== 'all')
const visibleGroups = computed(() => groups.value.filter(group => domainFor(group) === domain.value))
const tabs = computed(() => peopleSettings.value ? [
  { key: 'employee', label: '员工信息' }, { key: 'organization', label: '组织' }, { key: 'payroll', label: '薪酬' },
  ...(groups.value.some(group => domainFor(group) === 'other') || domain.value === 'other' ? [{ key: 'other', label: '其他分组' }] : []),
  { key: 'all', label: '全部字段' },
] : [
  { key: '', label: '全部' }, ...groups.value.map(group => ({ key: String(group.id), label: `${group.name} (${group.field_count})` })),
])
const selectedTab = computed({ get: () => peopleSettings.value ? domain.value : groupId.value, set: value => {
  if (peopleSettings.value) domain.value = value
  else groupId.value = value
} })
const legacyGroupId = computed(() => !peopleSettings.value && groupId.value !== '' ? Number(groupId.value) : undefined)
const keyword = ref('')
const searchKeyword = ref('')
const status = ref<boolean>()
const reload = ref(0)
const drawerOpen = ref(false)
const selectedId = ref<number | null>(null)
const selectedGroupId = ref<number>()
const filterOpen = ref(false)
const filterEntityId = ref<number>()
const filterStatus = ref<boolean>()
let groupRequest = 0
let entityRequest = 0

async function loadGroups() {
  const current = ++groupRequest
  groupError.value = false
  if (!canView.value) { groupsLoading.value = false; return }
  groupsLoading.value = true
  try {
    const response = await standardFieldsApi.groups()
    if (current !== groupRequest) return
    groups.value = response.items.filter(group => group.is_active)
    if (!groups.value.some(group => String(group.id) === groupId.value)) groupId.value = ''
  } catch {
    if (current === groupRequest) groupError.value = true
  } finally {
    if (current === groupRequest) groupsLoading.value = false
  }
}

watch(() => [canView.value, canEntityView.value, userStore.user?.id], async () => {
  const current = ++entityRequest
  entities.value = []; groups.value = []; groupId.value = ''; drawerOpen.value = false; filterOpen.value = false
  void loadGroups()
  if (canView.value && canEntityView.value) {
    try { const result = await masterDataApi.list({ limit: 100 }); if (current === entityRequest) entities.value = result.items }
    catch { if (current === entityRequest) entities.value = [] }
  }
}, { immediate: true, flush: 'sync' })
watch(() => [route.name, route.query.entity_id], () => {
  const id = Number(route.query.entity_id)
  entityId.value = Number.isSafeInteger(id) && id > 0 ? id : undefined
  domain.value = entityId.value ? 'all' : 'employee'
}, { immediate: true })
onBeforeUnmount(() => { ++groupRequest; ++entityRequest })

function search() { searchKeyword.value = keyword.value.trim() }
function clearSearch() { keyword.value = ''; search() }
function openCreate(group?: number) {
  if (!canView.value || !userStore.hasOp(menu, 'C')) return
  if (entityId.value && (!canEntityView.value || !userStore.hasOp('system.master_entities', 'C'))) return
  selectedGroupId.value = group; selectedId.value = null; drawerOpen.value = true
}
function openDetail(id: number) { selectedGroupId.value = undefined; selectedId.value = id; drawerOpen.value = true }
function updated() { ++reload.value; void loadGroups() }
function openFilter() { filterEntityId.value = entityId.value; filterStatus.value = status.value; filterOpen.value = true }
function applyFilter() { entityId.value = filterEntityId.value; status.value = filterStatus.value; filterOpen.value = false; search() }
function resetFilter() { filterEntityId.value = undefined; filterStatus.value = undefined; applyFilter() }
</script>

<template>
  <div class="standard-fields" :class="{ 'standard-fields--people': peopleSettings }">
    <PageTitle :title="peopleSettings ? '字段设置' : '标准字段目录'" :description="peopleSettings ? '按业务域管理字段。员工信息下的分组与敏感字段分类独立。' : '统一标准字段定义和敏感分类；不创建物理列、不自动开放报表。'" />
    <UiSurface class="standard-fields__controls" radius="all" min-width="0">
      <el-alert v-if="!canView" title="需要标准字段目录查看权限。" type="info" :closable="false" />
      <template v-else>
        <PerformanceLineTabs v-if="tabs.length > 1" v-model="selectedTab" :tabs="tabs" class="standard-fields__tabs" />
        <UiListToolbar v-model:keyword="keyword" search-placeholder="搜索编码、名称或业务定义" search-aria-label="搜索标准字段" search-fill wrap gap="var(--ui-toolbar-gap)" @search="search" @clear="clearSearch">
          <template #filters><PerformanceFilterButton label="筛选" @click="openFilter" /></template>
          <template #actions>
            <PermissionButton v-if="!sectionsMode && (!entityId || (canEntityView && userStore.hasOp('system.master_entities', 'C')))" :menu="menu" op="C" type="primary" @click="openCreate(legacyGroupId)">
              <el-icon><Plus /></el-icon>新建字段
            </PermissionButton>
          </template>
        </UiListToolbar>
        <StandardFieldCatalogTable v-if="!sectionsMode" :key="userStore.user?.id" :group-id="legacyGroupId" :entity-id="entityId" :keyword="searchKeyword" :status="status" :reload="reload" :can-entity-view="canEntityView" :page-scroll="peopleSettings" allow-reorder @detail="openDetail" />
      </template>
    </UiSurface>

    <template v-if="canView && sectionsMode">
      <UiSurface v-for="group in visibleGroups" :key="`${userStore.user?.id}:${group.id}`" radius="all" min-width="0">
        <StandardFieldCatalogTable :title="group.name" :group-id="group.id" :entity-id="entityId" :keyword="searchKeyword" :status="status" :reload="reload" :can-entity-view="canEntityView" page-scroll @create="openCreate(group.id)" @detail="openDetail" />
      </UiSurface>
      <UiSurface v-if="groupError || !visibleGroups.length" radius="all" min-width="0">
        <template v-if="groupError">
          <el-alert title="字段分组加载失败，可重试或切换到全部字段。" type="error" :closable="false" />
          <UiButton class="standard-fields__retry" variant="secondary" @click="loadGroups">重试</UiButton>
        </template>
        <div v-else-if="groupsLoading" role="status">正在加载字段分组…</div>
        <div v-else>该业务域暂无启用的字段分组。</div>
      </UiSurface>
    </template>

    <UiDialogShell v-model="filterOpen" title="筛选" width="var(--performance-dialog-width)">
      <div class="standard-fields__filter">
        <div class="standard-fields__filter-item">
          <label class="standard-fields__filter-label" for="filter-entity">归属实体</label>
          <el-select v-model="filterEntityId" id="filter-entity" placeholder="全部实体" clearable>
            <el-option v-for="entity in entities" :key="entity.id" :value="entity.id" :label="entity.name" />
          </el-select>
        </div>
        <div class="standard-fields__filter-item">
          <label class="standard-fields__filter-label" for="filter-status">状态</label>
          <el-select v-model="filterStatus" id="filter-status" placeholder="全部状态" clearable>
            <el-option :value="true" label="有效" />
            <el-option :value="false" label="停用" />
          </el-select>
        </div>
      </div>
      <template #footer>
        <UiButton variant="secondary" @click="resetFilter">重置</UiButton>
        <UiButton variant="primary" @click="applyFilter">确定</UiButton>
      </template>
    </UiDialogShell>

    <StandardFieldDrawer v-model="drawerOpen" :field-id="selectedId" :entity-id="entityId" :group-id="selectedGroupId" @changed="updated" />
  </div>
</template>

<style scoped>
.standard-fields { display: flex; flex-direction: column; gap: var(--spacing-4); box-sizing: border-box; min-height: 100%; width: 100%; min-width: 0; padding: var(--ui-page-padding); background: var(--ui-page-background); }
.standard-fields--people { min-width: min-content; }
.standard-fields__controls :deep(.list-toolbar:last-child) { margin-bottom: 0; }
.standard-fields__controls :deep(.toolbar-actions .el-icon) { margin-right: var(--spacing-1); }
.standard-fields__tabs { margin-bottom: var(--page-gap-toolbar-table); }
.standard-fields__retry { margin-top: var(--spacing-3); }
.standard-fields__filter { display: grid; gap: var(--ui-form-item-gap); }
.standard-fields__filter-item { display: grid; grid-template-columns: var(--ui-form-label-height) minmax(0, 1fr); gap: var(--ui-form-label-gap); align-items: center; }
.standard-fields__filter-label { color: var(--color-text-primary); font-weight: var(--ui-form-label-weight); line-height: var(--ui-form-label-line-height); }
</style>
