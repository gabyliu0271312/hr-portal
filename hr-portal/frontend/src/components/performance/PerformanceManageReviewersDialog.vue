<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { performanceReview360InviteApi, type PerformanceManager360InvitePreview } from '@/api/performance'
import UiButton from '../ui/UiButton.vue'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformanceReviewer360InviteBody from './PerformanceReviewer360InviteBody.vue'
import PerformanceSearchSelect from './PerformanceSearchSelect.vue'

const props = defineProps<{ taskId: number }>()
const emit = defineEmits<{ close: [] }>()
const roster = ref<PerformanceManager360InvitePreview>()
const error = ref('')
const hint = computed(() => {
  const data = roster.value
  const prefix = data?.exclude_default_invite_from_limit ? '除系统默认邀请外，' : ''
  const minimum = data?.minimum_invited_count ? `建议至少邀请 ${data.minimum_invited_count} 人，` : ''
  return `${prefix}${minimum}现已邀请 ${data?.count ?? 0} 人。上级和 HRBP 也可继续补充邀请 360° 评估人。`
})

async function load() {
  error.value = ''
  try {
    roster.value = await performanceReview360InviteApi.managerPreview(props.taskId)
  } catch (cause) {
    const status = (cause as { response?: { status?: number } }).response?.status
    error.value = status === 403 ? '当前名单不可查看' : status === 404 || status === 409 ? '当前任务的 360° 评估名单不可用' : '名单加载失败，请重试'
  }
}
onMounted(load)
</script>

<template>
  <PerformanceDialogShell :model-value="true" title="邀请 360° 评估人" width="var(--performance-manage-reviewers-dialog-width)" @update:model-value="emit('close')">
    <PerformanceReviewer360InviteBody v-if="roster" :items="roster.items" :voluntary-items="roster.voluntary_items" :total="roster.total" :minimum-hint="hint" manager-layout interactive>
      <template #search>
        <PerformanceSearchSelect :model-value="null" placeholder="搜索成员" aria-label="搜索成员（当前仅可查看名单）" hide-arrow disabled disabled-surface="white" />
      </template>
    </PerformanceReviewer360InviteBody>
    <div v-else-if="error" class="manage-reviewers-state" role="alert">
      {{ error }}
      <UiButton v-if="error === '名单加载失败，请重试'" variant="text" @click="load">重试</UiButton>
    </div>
    <p v-else class="manage-reviewers-state" role="status">正在加载评估人名单…</p>
    <template #footer>
      <div class="manage-reviewers-footer">
        <UiButton variant="secondary" @click="emit('close')">取消</UiButton>
        <UiButton variant="primary" @click="emit('close')">确定</UiButton>
      </div>
    </template>
  </PerformanceDialogShell>
</template>

<style scoped>
.manage-reviewers-state { margin: 0; padding-bottom: var(--spacing-3); color: var(--color-text-secondary); }
.manage-reviewers-footer { display: flex; justify-content: flex-end; gap: var(--performance-dialog-footer-button-gap); }
</style>
