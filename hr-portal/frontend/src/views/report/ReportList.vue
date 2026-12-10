<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { CopyDocument, Delete, Document, InfoFilled, Plus } from '@element-plus/icons-vue'
import PermissionButton from '@/components/PermissionButton.vue'
import SearchInput from '@/components/common/SearchInput.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiListToolbar from '@/components/ui/UiListToolbar.vue'
import UiPagination from '@/components/ui/UiPagination.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import UiTable, { type UiTableColumn } from '@/components/ui/UiTable.vue'
import UiTag from '@/components/ui/UiTag.vue'
import { useUserStore } from '@/stores/user'
import { formatDateTime } from '@/utils/datetime'
import { reportsApi, REPORT_VISIBILITY_LABELS, type ReportItem, type ReportVisibility } from '@/api/reports'
import { datasetsApi, type DatasetItem } from '@/api/datasets'

const DEFAULT_PAGE_SIZE = 20
const PAGE_SIZES = [10, DEFAULT_PAGE_SIZE, 50, 100]
const SEARCH_DEBOUNCE_MS = 300
const tokens = getComputedStyle(document.documentElement)
const metaColumnWidth = Number.parseFloat(tokens.getPropertyValue('--ui-report-list-meta-column-width')) || undefined
const actionColumnWidth = Number.parseFloat(tokens.getPropertyValue('--ui-report-list-action-column-width')) || undefined
const columns: UiTableColumn[] = [
  { key: 'name', label: '报表名称', fill: true },
  { key: 'description', label: '描述', fill: true },
  { key: 'dataset_name', label: '数据集', fill: true },
  { key: 'owner_name', label: '所有者', width: metaColumnWidth },
  { key: 'actions', label: '操作', width: actionColumnWidth, fixed: 'right' },
]

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()

function positiveInt(value: unknown, fallback: number) {
  const parsed = Number(value)
  return Number.isInteger(parsed) && parsed > 0 ? parsed : fallback
}

const visibilityTagVariants = { private: 'neutral-filled', scoped: 'yellow', public: 'success' } as const

const list = ref<ReportItem[]>([])
const datasets = ref<DatasetItem[]>([])
const loading = ref(false)
const reportTable = ref<InstanceType<typeof UiTable> | null>(null)
const loadError = ref('')
const pushing = ref<number | null>(null)
const copying = ref<number | null>(null)
const filterDataset = ref<number | null>(route.query.dataset ? positiveInt(route.query.dataset, 0) || null : null)
const filterKeyword = ref(typeof route.query.keyword === 'string' ? route.query.keyword : '')
const page = ref(positiveInt(route.query.page, 1))
const queryPageSize = positiveInt(route.query.page_size, DEFAULT_PAGE_SIZE)
const pageSize = ref(PAGE_SIZES.includes(queryPageSize) ? queryPageSize : DEFAULT_PAGE_SIZE)
let searchTimer: number | undefined
let requestSequence = 0

const hasFilters = computed(() => Boolean(filterDataset.value || filterKeyword.value.trim()))
const pageCount = computed(() => Math.max(1, Math.ceil(list.value.length / pageSize.value)))
const pagedList = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return list.value.slice(start, start + pageSize.value)
})

function changePageSize(size: number) {
  pageSize.value = size
  page.value = 1
}

function syncRouteQuery() {
  const query: Record<string, string> = {}
  if (filterDataset.value) query.dataset = String(filterDataset.value)
  if (filterKeyword.value.trim()) query.keyword = filterKeyword.value.trim()
  if (page.value > 1) query.page = String(page.value)
  if (pageSize.value !== DEFAULT_PAGE_SIZE) query.page_size = String(pageSize.value)
  void router.replace({ query })
}

async function load() {
  const sequence = ++requestSequence
  loading.value = true
  loadError.value = ''
  try {
    const result = await reportsApi.list({
      dataset_id: filterDataset.value || undefined,
      keyword: filterKeyword.value.trim() || undefined,
    })
    if (sequence !== requestSequence) return
    list.value = result
    if (page.value > pageCount.value) {
      page.value = 1
      syncRouteQuery()
    }
  } catch (e: any) {
    if (sequence !== requestSequence) return
    list.value = []
    loadError.value = e?.response?.data?.detail || '报表加载失败，请稍后重试'
  } finally {
    if (sequence === requestSequence) loading.value = false
  }
}

async function loadDatasets() {
  try {
    datasets.value = await datasetsApi.list()
  } catch {
    datasets.value = []
  }
}

function openDesigner(row?: ReportItem) {
  router.push({
    path: row ? `/report/designer/${row.id}` : '/report/designer/new',
    query: { returnTo: route.fullPath },
  })
}

function openRun(row: ReportItem) {
  router.push({ path: `/report/run/${row.id}`, query: { returnTo: route.fullPath } })
}

async function handlePush(row: ReportItem) {
  if (!canPush(row) || pushing.value === row.id) return
  pushing.value = row.id
  try {
    const results = await reportsApi.push(row.id)
    const failed = results.filter((result) => !result.ok)
    if (failed.length) {
      ElMessage.error(`推送完成，但 ${failed.length} 个目标失败：${failed[0].message || failed[0].target_name}`)
    } else {
      const rows = results.reduce((sum, result) => sum + (result.rows || 0), 0)
      ElMessage.success(`报表推送成功：${results.length} 个目标，${rows} 行`)
    }
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '推送失败')
  } finally {
    pushing.value = null
  }
}

async function handleCopy(row: ReportItem) {
  try {
    await ElMessageBox.confirm(
      `确认复制报表「${row.name}」？将生成一份完全相同的副本。`,
      '复制报表',
      { type: 'info', confirmButtonText: '确认复制' },
    )
  } catch {
    return
  }

  copying.value = row.id
  try {
    const detail = await reportsApi.get(row.id)
    const result = await reportsApi.create({
      name: `${row.name} - 副本`,
      description: detail.description,
      dataset_id: detail.dataset_id,
      config: detail.config,
      visibility: 'private',
      scope_strategy: detail.scope_strategy,
      acl: [],
    })
    ElMessage.success('报表已复制')
    router.push({ path: `/report/designer/${result.id}`, query: { returnTo: route.fullPath } })
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '复制失败')
  } finally {
    copying.value = null
  }
}

async function handleDelete(row: ReportItem) {
  try {
    await ElMessageBox.confirm(`确认删除报表「${row.name}」？该操作不可恢复。`, '删除确认', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  try {
    await reportsApi.remove(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '删除失败')
  }
}

function canCopy() {
  return userStore.hasOp('report.list', 'C')
}

function canPush(row: ReportItem) {
  return row.can_edit && Boolean(row.active_push_target_count) && userStore.hasOp('report.list', 'C')
}

function canDelete(row: ReportItem) {
  return row.can_edit && userStore.hasOp('report.list', 'D')
}

function hasSecondaryActions(row: ReportItem) {
  return canCopy() || canDelete(row)
}

function handleRowCommand(command: string, row: ReportItem) {
  if (command === 'copy') void handleCopy(row)
  if (command === 'delete') void handleDelete(row)
}

watch(filterDataset, () => {
  page.value = 1
  syncRouteQuery()
  void load()
})

watch(filterKeyword, () => {
  window.clearTimeout(searchTimer)
  if (!filterKeyword.value.trim()) {
    page.value = 1
    syncRouteQuery()
    void load()
    return
  }
  searchTimer = window.setTimeout(() => {
    page.value = 1
    syncRouteQuery()
    void load()
  }, SEARCH_DEBOUNCE_MS)
})

watch([page, pageSize], () => {
  syncRouteQuery()
  const body = reportTable.value?.$el.querySelector('.ui-table__body')
  if (body) body.scrollTop = 0
})

onMounted(async () => {
  await Promise.all([loadDatasets(), load()])
})

onBeforeUnmount(() => window.clearTimeout(searchTimer))
</script>

<template>
  <section class="report-list-page">
    <UiSurface class="report-surface" min-width="0" radius="all" padding="var(--report-inset)">
      <UiListToolbar class="report-toolbar" :keyword="filterKeyword" search-fill wrap>
        <template #search>
          <SearchInput
            v-model="filterKeyword"
            class="report-filter"
            width="var(--report-search-width)"
            placeholder="搜索报表名称"
            aria-label="搜索报表名称"
          />
        </template>
        <template #filters>
          <el-select v-model="filterDataset" placeholder="全部数据集" aria-label="筛选数据集" clearable class="report-filter">
            <el-option v-for="dataset in datasets" :key="dataset.id" :label="dataset.name" :value="dataset.id" />
          </el-select>
        </template>
        <template #actions>
          <PermissionButton class="create-report" menu="report.list" op="C" type="primary" @click="openDesigner()">
            <el-icon><Plus /></el-icon><span>新建报表</span>
          </PermissionButton>
        </template>
      </UiListToolbar>

      <div v-if="loadError && !loading" class="report-error" role="alert">
        <el-empty :description="loadError">
          <UiButton variant="primary" @click="load">重新加载</UiButton>
        </el-empty>
      </div>

      <template v-else>
        <UiTable ref="reportTable" class="report-table" :columns="columns" :rows="pagedList" :loading="loading" max-height="100%" aria-label="报表列表">
          <template #cell="{ row, column, value }">
            <div v-if="column.key === 'name'" class="report-name-line">
              <UiButton variant="link" class="report-name-link" :title="row.name" @click="openRun(row)">
                <span class="report-name-text">{{ row.name }}</span>
              </UiButton>
              <UiTag :variant="visibilityTagVariants[row.visibility as ReportVisibility]" size="small">
                {{ REPORT_VISIBILITY_LABELS[row.visibility as ReportVisibility] }}
              </UiTag>
              <el-tooltip :content="`更新时间：${formatDateTime(row.updated_at)}`" :trigger="['hover', 'focus']" placement="top">
                <el-icon class="report-info-icon" tabindex="0" aria-label="查看报表信息"><InfoFilled /></el-icon>
              </el-tooltip>
            </div>
            <span v-else-if="column.key === 'description'" class="report-description" :title="value || undefined">{{ value || '—' }}</span>
            <template v-else-if="column.key === 'dataset_name'">{{ value || `#${row.dataset_id}` }}</template>
            <template v-else-if="column.key === 'owner_name'">{{ value || '—' }}</template>
            <div v-else class="row-actions">
              <PermissionButton v-if="row.can_edit" menu="report.list" op="U" link @click="openDesigner(row)">编辑</PermissionButton>
              <PermissionButton v-else menu="report.list" op="C" link @click="openDesigner(row)">编辑为副本</PermissionButton>
              <PermissionButton v-if="canPush(row)" menu="report.list" op="C" link :disabled="pushing === row.id" @click="handlePush(row)">推送</PermissionButton>
              <el-dropdown v-if="hasSecondaryActions(row)" trigger="click" @command="handleRowCommand($event, row)">
                <UiButton variant="link" aria-label="更多操作">更多</UiButton>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item v-if="canCopy()" command="copy" :disabled="copying === row.id">
                      <el-icon><CopyDocument /></el-icon>复制
                    </el-dropdown-item>
                    <el-dropdown-item v-if="canDelete(row)" command="delete" divided class="danger-menu-item">
                      <el-icon><Delete /></el-icon>删除
                    </el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>
          </template>
          <template #empty="{ loading: tableLoading, text }">
            <span v-if="tableLoading" role="status">{{ text }}</span>
            <div v-else class="report-empty">
              <el-icon><Document /></el-icon>
              <span>{{ hasFilters ? '没有符合筛选条件的报表' : '暂无报表' }}</span>
              <small>{{ hasFilters ? '可调整数据集或名称后重试' : '新建报表后将在这里统一管理' }}</small>
            </div>
          </template>
        </UiTable>

        <footer class="report-pagination">
          <span class="result-count">共 {{ list.length }} 条</span>
          <UiPagination
            :page="page"
            :page-size="pageSize"
            :sizes="PAGE_SIZES"
            :total="list.length"
            :show-jump="false"
            @page-change="page = $event"
            @page-size-change="changePageSize"
          />
        </footer>
      </template>
    </UiSurface>
  </section>
</template>

<style scoped>
:global(html:has(.report-list-page)) { scrollbar-gutter: auto; }
.report-list-page {
  --report-inset: var(--ui-surface-padding);
  --report-search-width: var(--search-input-width);
  box-sizing: border-box;
  height: 100%;
  padding: var(--report-inset);
  background: var(--ui-page-background);
}
.report-surface { display: flex; flex-direction: column; height: 100%; min-height: var(--ui-table-empty-height); }
.report-toolbar, .report-pagination { flex: none; }
.report-filter { width: var(--search-input-width); max-width: 100%; }
.report-filter :deep(.el-select__wrapper) {
  --el-border-color: var(--control-border);
  min-height: var(--ui-toolbar-control-height);
}
.report-surface :deep(.toolbar-actions) { margin-inline-start: auto; }
.create-report { min-width: var(--ui-report-list-create-width); font-weight: var(--font-weight-normal); }
.report-table { display: flex; flex: 1 1 auto; flex-direction: column; min-height: 0; }
.report-table :deep(.ui-table__header) { flex: none; }
.report-table :deep(.ui-table__header .ui-table__grid) { border-top: 0; }
.report-table :deep(.ui-table__cell--head) { padding-block: var(--spacing-2); }
.report-table :deep(.ui-table__body) { min-height: 0; }
.report-name-line { display: flex; align-items: center; gap: var(--spacing-2); min-width: 0; }
.report-name-link { min-width: 0; font-weight: var(--font-weight-normal); }
.report-name-link:hover { text-decoration: underline; }
.report-name-text, .report-description { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.report-name-line .ui-tag, .report-info-icon { flex: none; }
.report-info-icon { color: var(--color-primary-hover); }
.report-info-icon:hover, .report-info-icon:focus-visible { color: var(--color-primary-active); }
.report-description, .result-count { color: var(--color-text-tertiary); }
.row-actions { display: flex; align-items: center; gap: var(--spacing-3); }
.row-actions :deep(.el-button + .el-button) { margin-inline-start: 0; }
.row-actions :deep(.el-button.is-link:not(.is-disabled)) { color: var(--color-primary-hover); }
.row-actions :deep(.el-button.is-link:not(.is-disabled):hover) { color: var(--color-primary-active); }
.danger-menu-item { color: var(--el-color-danger); }
.report-empty { display: grid; justify-items: center; gap: var(--spacing-2); padding: var(--spacing-7) 0; color: var(--color-text-placeholder); }
.report-empty .el-icon { font-size: var(--font-size-2xl); }
.report-empty small { font-size: var(--font-size-xs); }
.report-pagination {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--spacing-2);
  min-height: var(--ui-pagination-height);
  margin-top: var(--spacing-4);
}
.result-count { font-size: var(--font-size-md); }
.report-error { display: grid; flex: 1; min-height: var(--ui-table-empty-height); place-items: center; }
@media (max-width: 40em) {
  .report-list-page { --report-inset: var(--spacing-3); --report-search-width: 100%; }
  .el-select.report-filter { flex: 1; min-width: 0; }
}
</style>
