<template>
  <aside ref="sidebarRoot" class="review-sidebar" :class="{ 'is-collapsed': sidebarCollapsed, 'has-flyout': activeFlyoutCategory }" aria-label="绩效评估节点导航" @mouseleave="closeFlyout" @focusout="handleFocusOut" @keydown.esc="closeFlyout">
    <div class="sidebar-scroll">
      <div v-if="!sidebarCollapsed" class="cycle-section">
        <el-dropdown trigger="click" @command="emit('select-filter', $event)">
          <button class="cycle-picker" type="button">
            <span>{{ filterLabel }}</span>
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M11.22 18.46a1 1 0 0 0 1.56 0l8.305-10.334a1 1 0 0 0-.78-1.626H3.696a1 1 0 0 0-.78 1.626L11.22 18.46Z" fill="currentColor" /></svg>
          </button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item v-for="option in filterOptions" :key="String(option.value)" :command="option.value">
                <span>{{ option.label }}</span>
                <small v-if="option.secondary">{{ option.secondary }}</small>
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
      <slot name="cycle-actions" />
      <div v-if="!sidebarCollapsed" class="sidebar-divider" aria-hidden="true"></div>

      <div v-if="!props.categories.length && loading && !sidebarCollapsed" class="sidebar-empty" role="status">
        <span>正在加载导航…</span>
        <el-skeleton :rows="3" animated aria-hidden="true" />
      </div>
      <div v-else-if="!props.categories.length && !loading" class="sidebar-empty" role="status">当前周期暂无可处理的绩效评估任务</div>
      <div v-for="category in visibleCategories" :key="category.key" class="review-category">
        <button
          class="category-toggle"
          :class="{ active: category.nodes.some(node => nodeKey(node) === selectedNodeId) }"
          type="button"
          :aria-expanded="sidebarCollapsed ? openFlyoutKey === category.key : !collapsed[category.key]"
          @mouseenter="showFlyout(category.key)"
          @focus="showFlyout(category.key)"
          @click="toggleCategory(category.key)"
        >
          <span class="category-icon" :class="{ 'category-icon--management': ['hrbp', 'project_admin', 'admin'].includes(category.key) }" aria-hidden="true">
            <svg v-if="category.key === 'mine'" width="16" height="16" viewBox="0 0 24 24" fill="none"><path d="M15 6.5a3 3 0 1 0-6 0 3 3 0 0 0 6 0Zm2 0a5 5 0 1 1-10 0 5 5 0 0 1 10 0ZM4 19v2h16v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4Zm-2 0a6 6 0 0 1 6-6h8a6 6 0 0 1 6 6v2a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-2Z" fill="currentColor" /></svg>
            <svg v-else-if="category.key === 'others'" width="16" height="16" viewBox="0 0 24 24" fill="none"><path d="M10.5 1.5a5 5 0 1 1-.002 10.002A5 5 0 0 1 10.5 1.5Zm-3 5a3.001 3.001 0 0 0 6 0 3.001 3.001 0 0 0-6 0ZM4.125 18c-.08.32-.125.654-.125 1v1h8.5v2H4c-1.1 0-2-.9-2-2v-1a6 6 0 0 1 6-6h4.5v2H8a4.003 4.003 0 0 0-3.875 3Zm14.382 2.164L19.671 19H15a1 1 0 0 1 0-2h4.586l-1.079-1.079a1 1 0 1 1 1.414-1.414l2.829 2.828a1 1 0 0 1 0 1.415l-2.828 2.828a1 1 0 1 1-1.415-1.414Z" fill="currentColor" /></svg>
            <svg v-else-if="category.key === 'team'" width="16" height="16" viewBox="0 0 24 24" fill="none"><path d="M8.5 4.5a2.5 2.5 0 1 0 .001 5.001A2.5 2.5 0 0 0 8.5 4.5ZM4 7a4.5 4.5 0 1 1 9 0 4.5 4.5 0 0 1-9 0Zm1.835 7.5c-1.82 0-3.335 1.498-3.335 3.4v1.6h12v-1.6c0-1.901-1.515-3.4-3.335-3.4h-5.33ZM.5 17.9c0-2.982 2.39-5.4 5.335-5.4h5.33c2.945 0 5.335 2.418 5.335 5.4v1.6c0 1.1-.9 2-2 2h-12c-1.1 0-2-.9-2-2v-1.6Zm22 2.6h-4.135v-2H21.5v-.6c0-1.002-.845-1.9-2-1.9h-1.31a5.46 5.46 0 0 0-.985-2H19.5c2.21 0 4 1.746 4 3.9v1.6c.025.535-.49 1.02-1 1Zm-6-11a1.001 1.001 0 1 1 1 1c-.55 0-1-.447-1-1Zm1-3a3.001 3.001 0 0 0 0 6 3.001 3.001 0 0 0 0-6Z" fill="currentColor" /></svg>
            <svg v-else-if="category.key === 'hrbp'" width="16" height="16" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" data-icon="ContactsOutlined"><path d="M5 7a5 5 0 1 0 10.002-.002A5 5 0 0 0 5 7Zm8 0a3 3 0 0 1-6 0 3 3 0 0 1 6 0Zm-6 6a6 6 0 0 0-6 6v1.5c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V19a6 6 0 0 0-6-6H7Zm6 2a4 4 0 0 1 4 4v1.539H3V19a4 4 0 0 1 4-4h6Zm4-5a1 1 0 0 1 1-1h4a1 1 0 1 1 0 2h-4a1 1 0 0 1-1-1Zm3 4a1 1 0 0 1 1-1h1a1 1 0 1 1 0 2h-1a1 1 0 0 1-1-1Z" fill="currentColor" /></svg>
            <svg v-else-if="category.key === 'project_admin' || category.key === 'admin'" width="16" height="16" fill="none" xmlns="http://www.w3.org/2000/svg"><path fill-rule="evenodd" clip-rule="evenodd" d="M10 4.333a3.334 3.334 0 10-6.668.001 3.334 3.334 0 006.668 0zm-3.333 2a2 2 0 11.001-4.001 2 2 0 01-.001 4.001zM2.417 12a2.742 2.742 0 00-.084.667v.666h4c.184 0 .334.15.334.334v.666c0 .184-.15.334-.334.334H2c-.733 0-1-.267-1-1v-1a4 4 0 014-4h1.333c.184 0 .334.149.334.333v.667c0 .184-.15.333-.334.333H5c-1.243 0-2.287.85-2.583 2zm8.417-4.147a1 1 0 011 0l2.264 1.307a1 1 0 01.5.866v2.615a1 1 0 01-.5.866l-2.264 1.308a1 1 0 01-1 0l-2.265-1.308a1 1 0 01-.5-.866v-2.615a1 1 0 01.5-.866l2.265-1.307zm.5 1.25L9.402 10.22v2.23l1.932 1.115 1.931-1.115v-2.23l-1.931-1.115zm0 3.23a1 1 0 100-2 1 1 0 000 2z" fill="currentColor" /></svg>
            <svg v-else width="16" height="16" viewBox="0 0 24 24" fill="none"><path d="M19.602 3.06a1.5 1.5 0 1 1 2.898.777l-.388 1.449-2.898-.776.388-1.45Zm-.774 2.888 2.898.777-3.897 14.543c-.076.285-.24.54-.468.727l-1.48 1.218a.17.17 0 0 1-.268-.073l-.65-1.798a1.394 1.394 0 0 1-.036-.835l3.901-14.559ZM3 3a1 1 0 1 0 0 2h12a1 1 0 1 0 0-2H3Zm-1 9a1 1 0 0 1 1-1h9a1 1 0 1 1 0 2H3a1 1 0 0 1-1-1Zm1 7a1 1 0 1 0 0 2h7a1 1 0 1 0 0-2H3Z" fill="currentColor" /></svg>
          </span>
          <span class="category-label">{{ category.label }}</span>
          <span v-if="sidebarCollapsed && openFlyoutKey === category.key" class="flyout-notch" aria-hidden="true"><span class="flyout-notch-inner"></span></span>
          <svg class="category-arrow" :class="{ collapsed: collapsed[category.key] }" width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m7.586 20.486.707.707a1 1 0 0 0 1.414 0l7.778-7.778a2 2 0 0 0 0-2.829L9.707 2.808a1 1 0 0 0-1.414 0l-.707.707a1 1 0 0 0 0 1.414l7.07 7.072-7.07 7.07a1 1 0 0 0 0 1.415Z" fill="currentColor" /></svg>
        </button>
        <div v-show="!sidebarCollapsed && !collapsed[category.key]" class="review-node-list">
          <button
            v-for="node in category.nodes"
            :key="nodeKey(node)"
            class="review-node"
            :class="{ active: nodeKey(node) === selectedNodeId }"
            type="button"
            @click="emit('select-node', node)"
          >
            <span class="node-group">
              <span class="node-label">{{ node.node_name }}</span>
              <em v-if="showNodeStatus && node.node_type !== 'result_view' && node.show_status !== false && node.status !== 'completed'" :class="`status-${node.status}`">{{ statusLabel[node.status] }}</em>
            </span>
          </button>
          <p v-if="!category.nodes.length" class="category-empty">暂无事项</p>
        </div>
      </div>
    </div>
    <nav v-if="sidebarCollapsed && activeFlyoutCategory" class="sidebar-flyout" :aria-label="activeFlyoutCategory.label">
      <button
        v-for="node in activeFlyoutCategory.nodes"
        :key="nodeKey(node)"
        type="button"
        class="flyout-node"
        :class="{ active: nodeKey(node) === selectedNodeId }"
        @click="selectFlyoutNode(node)"
      >{{ node.node_name }}</button>
      <p v-if="!activeFlyoutCategory.nodes.length" class="flyout-empty">暂无事项</p>
    </nav>
    <button class="sidebar-collapse" type="button" :aria-label="sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'" :aria-expanded="!sidebarCollapsed" @click="toggleSidebar">
      <span class="universe-icon">
        <svg :class="{ flipped: sidebarCollapsed }" width="16" height="16" viewBox="0 0 24 24" fill="none" data-icon="LeftSmallCcmOutlined" aria-hidden="true"><path d="M15.707 4.293a1 1 0 0 1 0 1.414L9.414 12l6.293 6.293a1 1 0 0 1-1.414 1.414l-7-7a1 1 0 0 1 0-1.414l7-7a1 1 0 0 1 1.414 0Z" fill="currentColor" /></svg>
      </span>
    </button>
  </aside>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import type { PerformanceReviewCategory, PerformanceReviewNode, PerformanceReviewOverview } from '@/api/performance'

export interface SidebarFilterOption {
  value: number | string
  label: string
  secondary?: string
}

export interface ReviewNavigationNode extends PerformanceReviewNode {
  navigation_id?: string
  project_id?: number
}

const nodeKey = (node: ReviewNavigationNode) => node.navigation_id || node.node_id

const props = withDefaults(defineProps<{
  categories: Array<Omit<PerformanceReviewCategory, 'nodes'> & { nodes: ReviewNavigationNode[] }>
  projects: PerformanceReviewOverview['projects']
  activeProject: PerformanceReviewOverview['active_project']
  selectedNodeId: string
  loading?: boolean
  filterOptions?: SidebarFilterOption[]
  activeFilterValue?: number | string
  filterPlaceholder?: string
  showNodeStatus?: boolean
}>(), {
  filterOptions: undefined,
  activeFilterValue: undefined,
  filterPlaceholder: '暂无绩效周期',
  showNodeStatus: true,
})

const emit = defineEmits<{
  'select-project': [projectId: number | string]
  'select-filter': [value: number | string]
  'select-node': [node: PerformanceReviewNode]
}>()

const filterLabel = computed(() => {
  if (props.filterOptions) {
    const active = props.filterOptions.find(option => String(option.value) === String(props.activeFilterValue))
    return active?.label || (props.loading ? '加载中…' : props.filterPlaceholder)
  }
  return props.activeProject?.cycle_name || (props.loading ? '加载中…' : '暂无绩效周期')
})

const filterOptions = computed<SidebarFilterOption[]>(() => {
  if (props.filterOptions) return props.filterOptions
  return props.projects.map(project => ({
    value: project.project_id,
    label: project.cycle_name,
    secondary: project.project_name,
  }))
})

const collapsed = ref<Record<string, boolean>>({})
const visibleCategories = computed(() => props.categories.filter(category => category.nodes.length > 0))
const sidebarCollapsed = ref(false)
const sidebarRoot = ref<HTMLElement | null>(null)
const openFlyoutKey = ref<string | null>(null)
const activeFlyoutCategory = computed(() => props.categories.find(category => category.key === openFlyoutKey.value) || null)

function closeFlyout() {
  openFlyoutKey.value = null
}

function showFlyout(key: string) {
  if (sidebarCollapsed.value) openFlyoutKey.value = key
}

function toggleSidebar() {
  sidebarCollapsed.value = !sidebarCollapsed.value
  closeFlyout()
}

function toggleCategory(key: string) {
  if (sidebarCollapsed.value) {
    showFlyout(key)
    return
  }
  collapsed.value[key] = !collapsed.value[key]
}

function selectFlyoutNode(node: PerformanceReviewNode) {
  emit('select-node', node)
  closeFlyout()
}

function handleFocusOut(event: FocusEvent) {
  if (!sidebarRoot.value?.contains(event.relatedTarget as Node | null)) closeFlyout()
}

function handleOutsidePointer(event: PointerEvent) {
  if (!sidebarRoot.value?.contains(event.target as Node | null)) closeFlyout()
}

onMounted(() => document.addEventListener('pointerdown', handleOutsidePointer))
onUnmounted(() => document.removeEventListener('pointerdown', handleOutsidePointer))

const statusLabel: Record<PerformanceReviewNode['status'], string> = {
  pending: '待完成',
  not_started: '未开始',
  overdue: '已逾期',
  completed: '已完成',
}
</script>

<style scoped>
.review-sidebar { position: relative; z-index: 40; width: 260px; height: 100%; min-height: 0; flex: 0 0 260px; box-sizing: border-box; background: var(--color-bg-card); color: var(--color-text-primary); box-shadow: 1px 0 0 var(--color-border-light); }
.sidebar-scroll { height: 100%; box-sizing: border-box; overflow-y: auto; padding: 14px 0 24px 8px; }
.review-sidebar.is-collapsed { width: 72px; flex-basis: 72px; box-shadow: 4px 0 6px rgba(31, 35, 41, 0.03); }
.is-collapsed .sidebar-scroll { overflow: visible; padding: 8px; }
.is-collapsed .category-toggle { position: relative; width: 56px; height: auto; flex-direction: column; align-items: center; margin: 2px 0; padding: 4px; border-radius: 4px; text-align: center; }
.is-collapsed .category-toggle.active { background: rgba(51, 112, 255, 0.12); color: var(--color-primary); font-weight: 500; }
.is-collapsed .category-icon { height: 21px; align-items: center; flex: 0 0 21px; margin: 0; color: inherit; }
.is-collapsed .category-icon svg { width: 14px; height: 14px; }
.is-collapsed .category-label { width: 48px; overflow: visible; font-size: 12px; line-height: 18px; text-overflow: clip; white-space: normal; word-break: break-all; }
.is-collapsed .category-arrow { display: none; }
.flyout-notch { position: absolute; top: 50%; right: -8px; z-index: 1000; width: 0; height: 0; border: 6px solid transparent; border-right-color: rgba(31, 35, 41, 0.15); transform: translateY(-50%); pointer-events: none; }
.flyout-notch-inner { position: absolute; top: -5px; left: -3px; width: 0; height: 0; border: 5px solid transparent; border-right-color: var(--color-bg-card); }
.sidebar-flyout { position: absolute; top: 0; left: 72px; z-index: 5; width: 188px; height: 100%; box-sizing: border-box; overflow-y: auto; padding: 10px 8px 8px; border-left: 1px solid rgba(31, 35, 41, 0.15); background: var(--color-bg-card); box-shadow: 4px 0 6px rgba(31, 35, 41, 0.03); }
.flyout-node { display: block; width: 100%; min-height: 36px; margin: 2px 0; padding: 8px; border: 0; border-radius: 4px; background: transparent; color: var(--color-text-primary); cursor: pointer; font-size: 12px; line-height: 20px; text-align: left; word-break: break-word; }
.flyout-node:hover:not(.active) { background: rgba(31, 35, 41, 0.08); }
.flyout-node.active { background: var(--performance-tag-blue-background); color: var(--color-primary); font-weight: 500; }
.flyout-empty { margin: 8px; color: var(--color-text-placeholder); font-size: 12px; }
.is-collapsed.has-flyout .sidebar-collapse { right: -204px; z-index: 6; }
.cycle-section, .project-section { padding: 0 16px 8px; }
.project-picker { font-weight: 400; }
.sidebar-empty { padding: 12px 16px; color: var(--color-text-placeholder); font-size: 12px; line-height: 20px; }
.cycle-picker { display: flex; width: 100%; align-items: center; justify-content: flex-start; gap: 8px; height: 30px; padding: 0; border: 0; border-radius: 6px; background: transparent; color: var(--color-text-primary); cursor: pointer; font-size: 14px; font-weight: 600; line-height: 26px; text-align: left; }
.cycle-picker:hover { background: rgba(31, 35, 41, 0.06); }
.cycle-picker svg { color: var(--color-text-tertiary); }
.sidebar-divider { height: 1px; margin: 0 8px 4px; background: rgba(31, 35, 41, 0.15); }
.review-category { min-width: 0; }
.category-toggle { display: flex; width: calc(100% - 16px); height: 38px; align-items: center; margin: 1px 8px; padding: 0 16px; border: 0; border-radius: 6px; background: transparent; color: var(--color-text-tertiary); cursor: pointer; font-size: 14px; font-weight: 400; line-height: 22px; text-align: left; transition: color .1s linear, background .1s linear; }
.category-toggle:hover { background: rgba(31, 35, 41, 0.08); }
.category-icon { display: flex; flex: 0 0 16px; margin-right: 8px; color: var(--color-text-tertiary); }
.review-sidebar .category-icon--management { color: var(--color-text-tertiary); }
.review-sidebar .category-icon--management svg { width: 16px; height: 16px; }
.category-label { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.category-arrow { flex: 0 0 14px; margin-left: auto; color: var(--color-text-placeholder); transform: rotate(90deg); transition: transform .4s cubic-bezier(.34,.69,.1,1); }
.category-arrow.collapsed { transform: rotate(0deg); }
.review-node-list { display: flex; flex-direction: column; min-width: 0; }
.review-node { display: flex; width: calc(100% - 16px); min-height: 38px; align-items: stretch; margin: 1px 8px; padding: 0 8px 0 40px; border: 0; border-radius: 6px; background: transparent; color: var(--color-text-primary); cursor: pointer; font-size: 14px; font-weight: 400; line-height: 22px; text-align: left; transition: color .1s linear, background .1s linear; }
.node-group { display: flex; width: 100%; min-width: 0; min-height: 38px; align-items: baseline; justify-content: space-between; gap: 8px; padding: 8px 0; border-radius: 4px; box-sizing: border-box; font: inherit; }
.review-node:hover:not(.active) { background: rgba(31, 35, 41, 0.1); }
.review-node.active { background: rgba(20, 86, 240, 0.15); color: var(--color-primary); font-weight: 500; }
.node-label { min-width: 0; margin-right: 8px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font: inherit; }
.review-node em { display: flex; max-width: 100%; flex: 0 0 auto; align-items: center; overflow: hidden; padding: 0 6px; border-radius: 4px; color: var(--color-text-primary); font-size: 12px; font-style: normal; font-weight: 400; line-height: 22px; white-space: nowrap; }
.review-node em.status-pending { background: var(--performance-review-status-pending-background); color: var(--performance-review-status-pending-text); }
.review-node em.status-overdue { background: var(--performance-review-status-overdue-background); color: var(--performance-completion-error-color); }
.review-node em.status-not_started { background: rgba(31, 35, 41, 0.1); color: var(--color-text-primary); }
.review-node em.status-completed { background: var(--performance-review-status-completed-background); color: var(--performance-review-status-completed-text); }
.category-empty { margin: 4px 8px 8px 48px; color: var(--color-text-placeholder); font-size: 12px; }
.sidebar-collapse { position: absolute; top: 50%; right: calc(-1 * var(--performance-review-collapse-width)); z-index: 4; display: grid; width: var(--performance-review-collapse-width); height: var(--performance-review-collapse-height); place-items: center; padding: 0; border: 0; border-radius: 0 var(--performance-review-collapse-radius) var(--performance-review-collapse-radius) 0; background: var(--color-bg-card); color: var(--performance-review-collapse-color); box-shadow: none; cursor: pointer; transform: translateY(-50%); }
.universe-icon { display: inline-block; line-height: 0; }
.universe-icon svg { display: inline-block; width: 16px; height: 16px; overflow: hidden; transition: transform .2s ease; }
.universe-icon svg.flipped { transform: rotate(180deg); }
.is-collapsed .sidebar-collapse { color: var(--performance-review-collapse-color); }
.sidebar-collapse:hover, .sidebar-collapse:focus-visible { color: var(--color-primary); box-shadow: var(--performance-review-collapse-shadow); }
:deep(.el-dropdown-menu__item) { display: flex; min-width: 220px; justify-content: space-between; gap: 18px; }
:deep(.el-dropdown-menu__item small) { color: var(--color-text-placeholder); }
@media (max-width: 720px) { .review-sidebar { width: 100%; height: auto; flex-basis: auto; } .sidebar-scroll { padding: 14px 8px 16px; } .review-node-list { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); } .review-node { width: auto; padding-left: 16px; } }
</style>
