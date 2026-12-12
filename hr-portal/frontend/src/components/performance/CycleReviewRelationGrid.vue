<script setup lang="ts">
import { computed } from 'vue'
import type { ReviewRelation, ReviewRelationLog } from '@/api/performanceReviewRelations'
import UiButton from '@/components/ui/UiButton.vue'
import UiPagination from '@/components/ui/UiPagination.vue'
import UiTable from '@/components/ui/UiTable.vue'
import MetricTemplateEmptyIllustration from './MetricTemplateEmptyIllustration.vue'
import PerformanceLoadingIndicator from './PerformanceLoadingIndicator.vue'
import PerformanceMemberIdentity from './PerformanceMemberIdentity.vue'

const props = defineProps<{
  kind: 'relations' | 'logs'
  rows: ReviewRelation[] | ReviewRelationLog[]
  page: number
  pageSize: number
  total: number
  loading: boolean
  error: string
}>()
const emit = defineEmits<{ page: [page: number]; retry: [] }>()
const relations = [
  { key: 'project_name_zh', label: '项目', minWidth: 150 },
  { key: 'member_name', label: '成员', minWidth: 150 },
  { key: 'member_role', label: '成员角色', minWidth: 110 },
  { key: 'manager_name', label: '项目上级', minWidth: 150 },
  { key: 'manager_role', label: '项目上级角色', minWidth: 130 },
  { key: 'action', label: '操作', minWidth: 85 },
]
const logs = [
  { key: 'filename', label: '导入文件', minWidth: 190 },
  { key: 'imported_by', label: '导入人', minWidth: 150 },
  { key: 'imported_at', label: '导入时间', minWidth: 180 },
  { key: 'result', label: '导入结果', minWidth: 140 },
  { key: 'action', label: '操作', minWidth: 85 },
]
const isLog = computed(() => props.kind === 'logs')
const name = computed(() => isLog.value ? '导入记录' : '评估关系')
const dateFormat = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'short', timeStyle: 'medium', hour12: false })
function formatDate(value: string) {
  const date = Date.parse(value)
  return Number.isFinite(date) ? dateFormat.format(date) : '—'
}
</script>

<template>
  <UiTable
    class="cycle-relation-grid"
    :class="{ 'cycle-relation-grid--logs': isLog }"
    :columns="isLog ? logs : relations"
    :rows="error ? [] : rows"
    :loading="loading"
    :aria-label="name"
    empty-text="暂无内容"
  >
    <template #cell="{ row, column, value }">
      <PerformanceMemberIdentity v-if="column.key === 'member_name'" :display-name="value" :avatar-url="row.member_avatar_url" :fallback-text="row.member_avatar_fallback_text" />
      <PerformanceMemberIdentity v-else-if="column.key === 'manager_name'" :display-name="value" :avatar-url="row.manager_avatar_url" :fallback-text="row.manager_avatar_fallback_text" />
      <span v-else-if="column.key === 'project_name_zh'">{{ value || row.project_name_en || '—' }}</span>
      <span v-else-if="column.key === 'imported_at'">{{ formatDate(value) }}</span>
      <span v-else>{{ value || '—' }}</span>
    </template>
    <template #empty="{ loading: busy, text }">
      <PerformanceLoadingIndicator v-if="busy" :label="`正在加载${name}`" />
      <div v-else-if="error" class="cycle-relation-grid__state" role="alert">
        <span>{{ error }}</span>
        <UiButton v-if="error !== '无权查看该周期的评估关系'" variant="link" @click="emit('retry')">重试</UiButton>
      </div>
      <div v-else class="cycle-relation-grid__state">
        <MetricTemplateEmptyIllustration />
        <span>{{ text }}</span>
      </div>
    </template>
  </UiTable>
  <UiPagination v-if="!loading && !error && total > pageSize" class="cycle-relation-grid__pagination" :page="page" :page-size="pageSize" :total="total" :show-size="false" :show-jump="false" @page-change="emit('page', $event)" />
</template>

<style scoped>
.cycle-relation-grid { --ui-table-empty-height: var(--performance-cycle-relation-empty-height); }
.cycle-relation-grid--logs { --ui-table-header-background: var(--color-bg-card); }
.cycle-relation-grid__state { display: grid; justify-items: center; gap: var(--spacing-4); }
.cycle-relation-grid__pagination { justify-content: flex-end; margin-top: var(--spacing-4); }
</style>
