<template>
  <section class="todo-section">
    <h2 class="todo-title">我的待办</h2>
    <PerformanceLineTabs v-model="selected" class="todo-card todo-tabs" :tabs="tabs" label="我的待办" workbench>
      <ul v-if="items.length" class="todo-list">
        <li v-for="item in items" :key="item.key" class="todo-item">
          <span class="performance-workbench-icon-tile" aria-hidden="true"><component :is="item.icon" /></span>
          <div class="todo-content">
            <div class="todo-heading">
              <span class="todo-name" :title="item.name">{{ item.name }}</span>
              <span v-if="item.deadlineLabel" class="todo-deadline" :class="{ 'is-overdue': item.overdue }">{{ item.deadlineLabel }}</span>
            </div>
            <div class="todo-meta">
              <span>截止时间: {{ item.dueAt }}</span>
              <span v-if="item.pendingCount !== undefined" class="todo-count">待评估：{{ item.pendingCount }} 人</span>
            </div>
          </div>
          <UiButton :href="item.href" :variant="selected === 'pending' ? 'outline-primary' : 'secondary'" class="todo-action" @click="$emit('navigate', item.href, $event)">{{ selected === 'pending' ? '去完成' : '查看' }}</UiButton>
        </li>
      </ul>
      <div v-else class="todo-empty" role="status">暂无内容</div>
    </PerformanceLineTabs>
  </section>
</template>

<script setup lang="ts">
import { computed, type Component } from 'vue'
import PerformanceLineTabs from './PerformanceLineTabs.vue'
import UiButton from '@/components/ui/UiButton.vue'

export interface WorkbenchTodoItem {
  key: string
  name: string
  href: string
  icon: Component
  deadlineLabel: string
  overdue: boolean
  dueAt: string
  pendingCount?: number
}

const props = defineProps<{ pendingCount: number; completedCount: number; items: WorkbenchTodoItem[] }>()
const selected = defineModel<string>({ required: true })
defineEmits<{ navigate: [href: string, event: MouseEvent] }>()
const tabs = computed(() => [
  { key: 'pending', label: `待完成 (${props.pendingCount})` },
  { key: 'completed', label: `已完成 (${props.completedCount})` },
])
</script>

<style scoped>
.todo-title { margin: 0 0 var(--spacing-4); color: var(--performance-workbench-muted); font-size: var(--performance-page-title-size); font-weight: var(--font-weight-semibold); line-height: var(--line-height-base); }
.todo-card { padding: var(--performance-workbench-hairline); border-radius: var(--radius-lg); background: var(--color-bg-card); box-shadow: var(--performance-workbench-card-outline); overflow: hidden; }
.todo-list { display: grid; gap: var(--spacing-4); list-style: none; margin: 0; padding: var(--spacing-5) var(--spacing-5) var(--spacing-4); }
.todo-item { display: flex; align-items: center; gap: var(--spacing-4); }
.todo-content { display: grid; min-width: 0; flex: 1; gap: var(--spacing-1); }
.todo-heading, .todo-meta { display: flex; min-width: 0; align-items: center; flex-wrap: wrap; column-gap: var(--spacing-2); }
.todo-name { overflow: hidden; color: var(--color-text-primary); font-size: var(--font-size-md); line-height: var(--performance-button-line-height); text-overflow: ellipsis; white-space: nowrap; }
.todo-meta { color: var(--color-text-tertiary); font-size: var(--font-size-xs); line-height: var(--performance-button-line-height-small); }
.todo-count { position: relative; padding-inline-start: calc(var(--spacing-2) + var(--performance-workbench-hairline)); }
.todo-count::before { content: ''; position: absolute; inset-inline-start: 0; inset-block-start: 50%; width: var(--performance-workbench-hairline); height: var(--performance-workbench-todo-divider-height); transform: translateY(-50%); background: var(--color-border); }
.todo-action.performance-button--secondary { position: relative; border: 0; }
.todo-action.performance-button--secondary::after { content: ''; position: absolute; inset: 0; pointer-events: none; border-radius: inherit; box-shadow: inset 0 0 0 var(--performance-workbench-hairline) var(--performance-button-secondary-border); }
.todo-deadline { padding-inline: var(--ui-tag-padding-x); border-radius: var(--ui-tag-radius); background: var(--performance-workbench-deadline-background); color: var(--performance-workbench-deadline-text); font-size: var(--font-size-xs); line-height: var(--ui-tag-small-height); }
.todo-deadline.is-overdue { color: var(--performance-workbench-todo-overdue-text); background: var(--performance-workbench-todo-overdue-background); }
.todo-empty { padding: var(--spacing-7) var(--spacing-5); color: var(--performance-workbench-muted); font-size: var(--font-size-md); text-align: center; }
</style>
