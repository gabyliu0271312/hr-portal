<template>
  <el-container class="performance-app">
    <div class="performance-header">
      <div class="header-left">
        <AppSwitcher current="performance" />
        <PerformanceBrand label="创梦绩效" />
        <nav class="performance-tabs">
          <button
            v-for="tab in visibleTabs"
            :key="tab.path"
            class="tab-button"
            :class="{ active: isActive(tab.path) }"
            type="button"
            @click="selectTab(tab)"
          >
            {{ tab.label }}
          </button>
        </nav>
      </div>
      <div class="header-right">
        <el-dropdown trigger="click" @command="handleUserCommand">
          <button class="user-trigger" type="button">
            <UiPersonAvatar v-bind="personAvatarProps(employeeSwitchSession?.effective_identity ?? account)" size="var(--ui-person-avatar-account-size)" />
            <span class="user-name">{{ employeeSwitchSession?.effective_identity.display_name || account?.display_name }}</span>
            <el-icon><ArrowDown /></el-icon>
          </button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item v-if="canAdmin && !employeeSwitchSession" command="settings">后台管理</el-dropdown-item>
              <el-dropdown-item v-if="switchCapability?.can_switch" command="switch">切换用户</el-dropdown-item>
              <el-dropdown-item v-if="employeeSwitchSession" command="restore">恢复本人</el-dropdown-item>
              <el-dropdown-item v-if="!userStore.standalone" command="switch-records">消息测试记录</el-dropdown-item>
              <el-dropdown-item command="logout" :divided="canAdmin">退出登录</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </div>

    <div v-if="employeeSwitchSession" class="identity-switch-banner" role="status">
      <span>正在以「{{ employeeSwitchSession.effective_identity.display_name }} · {{ employeeSwitchSession.effective_identity.employee_no }}」身份测试；实际操作者：{{ account?.display_name }}。业务操作真实生效，原业务接收方始终禁投。</span>
      <el-button size="small" @click="restoreIdentity">恢复本人</el-button>
    </div>
    <el-alert v-if="employeeSwitchNotice" type="warning" :closable="false" :title="employeeSwitchNotice" />
    <PerformanceIdentitySwitchDialog v-model="switchDialog" />
    <PerformanceIdentitySwitchRecords v-model="recordsDialog" />
    <el-container class="performance-body">
      <el-aside v-if="!route.meta.hideAside && !isWorkbench && !isReview && !isProjectManagement" width="220px" class="performance-aside">
        <div class="aside-title">{{ activeTab?.label || '绩效管理' }}</div>
        <div
          v-for="item in activeMenu"
          :key="item.key"
          class="menu-item"
          :class="{ active: item.path === route.path }"
          @click="router.push(item.path)"
        >
          {{ item.label }}
        </div>
      </el-aside>

      <el-main :class="['performance-main', { 'workbench-main-scroll': isWorkbench, 'review-main': isReview || isProjectManagement, 'reference-main': isReferenceDetail }]">
        <div v-if="employeeSwitchTransitioning" role="status">正在切换绩效用户…</div>
        <router-view v-else :key="employeeSwitchEpoch" />
      </el-main>
    </el-container>
    <GlobalAiAssistant v-if="!userStore.standalone && !employeeSwitchSession && !isReferenceDetail" />
  </el-container>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowDown } from '@element-plus/icons-vue'
import { useUserStore } from '@/stores/user'
import UiPersonAvatar from '@/components/ui/UiPersonAvatar.vue'
import { personAvatarProps } from '@/components/ui/personAvatar'
import { performanceApi, type PerformanceAccessContext } from '@/api/performance'
import { usePerformanceIdentityHeartbeat } from '@/composables/usePerformanceIdentityHeartbeat'
import { canManagePerformanceSettings } from '@/utils/performanceSettingsAccess'
import { openPerformanceSettingsInNewTab } from '@/utils/performanceSettingsNavigation'
import GlobalAiAssistant from '@/components/GlobalAiAssistant.vue'
import PerformanceBrand from '@/components/performance/PerformanceBrand.vue'
import AppSwitcher from '@/components/app-switcher/AppSwitcher.vue'
import PerformanceIdentitySwitchDialog from '@/components/performance/PerformanceIdentitySwitchDialog.vue'
import PerformanceIdentitySwitchRecords from '@/components/performance/PerformanceIdentitySwitchRecords.vue'
import { identitySwitchApi, type SwitchCapability } from '@/api/identitySwitch'
import { employeeSwitchSession, employeeSwitchEpoch, employeeSwitchTransitioning, employeeSwitchNotice, clearEmployeeSwitch } from '@/stores/identitySwitch'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'

interface PerformanceMenuItem {
  key: string
  label: string
  path: string
}

interface PerformanceTab {
  key: 'workbench' | 'review' | 'project-management'
  label: string
  path: string
  menu: PerformanceMenuItem[]
}

usePerformanceIdentityHeartbeat()

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()
const projectContext = usePerformanceProjectContextStore()

const performanceContext = ref<PerformanceAccessContext | null>(null)
const account = computed(() => userStore.standalone ? userStore.performanceContext : userStore.user)
const canAdmin = computed(() =>
  canManagePerformanceSettings(userStore.standalone ? performanceContext.value?.portal_entry_permissions || [] : userStore.menus.map((menu) => menu.code), performanceContext.value),
)
const isWorkbench = computed(() => route.path === '/performance/workbench')
const isReview = computed(() => route.path === '/performance/review')
const isReferenceDetail = computed(() => route.name === 'PerformanceReferenceDetail')
const isProjectManagement = computed(() => route.path === '/performance/project-management')

const tabs = computed<PerformanceTab[]>(() => [
  {
    key: 'workbench',
    label: '工作台',
    path: '/performance/workbench',
    menu: [
      { key: 'todo', label: '我的待办', path: '/performance/workbench' },
      { key: 'mine', label: '我的绩效', path: '/performance/workbench' },
      { key: 'team', label: '团队进度', path: '/performance/workbench' },
      { key: 'appeals', label: '申诉处理', path: '/performance/workbench' },
    ],
  },
  {
    key: 'review',
    label: '绩效评估',
    path: '/performance/review',
    menu: [
      { key: 'current', label: '当前周期', path: '/performance/review' },
      { key: 'summary', label: '工作内容总结', path: '/performance/review' },
      { key: 'self', label: '员工自评', path: '/performance/review' },
      { key: 'manager', label: '上级评价', path: '/performance/review' },
      { key: 'project', label: '项目评价', path: '/performance/review' },
      { key: 'calibration', label: '校准管理', path: '/performance/review' },
      { key: 'results', label: '结果查看', path: '/performance/review' },
      { key: 'appeal-feedback', label: '申诉反馈', path: '/performance/review' },
    ],
  },
  {
    key: 'project-management',
    label: '项目管理',
    path: '/performance/project-management',
    menu: [],
  },
])

const visibleTabs = computed(() => {
  if (projectContext.navigationLoading) return [tabs.value[0]]
  if (projectContext.navigation?.active_cycle?.cycle_id !== projectContext.activeCycleId) return [tabs.value[0]]
  return tabs.value.filter(tab => tab.key === 'workbench'
    || (tab.key === 'review' ? projectContext.navigation?.can_review : projectContext.navigation?.can_manage))
})
const activeTab = computed(() =>
  visibleTabs.value.find((tab) => route.path === tab.path || route.path.startsWith(`${tab.path}/`))
    || visibleTabs.value[0]
)
const activeMenu = computed(() => activeTab.value?.menu ?? [])

function isActive(path: string) {
  return !isReferenceDetail.value && (route.path === path || route.path.startsWith(`${path}/`))
}

function selectTab(tab: PerformanceTab) {
  router.push(tab.path)
}

async function handleUserCommand(command: 'settings' | 'logout' | 'switch' | 'restore' | 'switch-records') {
  if (command === 'switch') { switchDialog.value = true; return }
  if (command === 'restore') { await restoreIdentity(); return }
  if (command === 'switch-records') { recordsDialog.value = true; return }
  if (command === 'settings') {
    openPerformanceSettingsInNewTab()
    return
  }
  await userStore.logout()
  await router.replace({ name: 'Login' })
}

const switchDialog = ref(false)
const recordsDialog = ref(false)
const switchCapability = ref<SwitchCapability | null>(null)
async function refreshIdentity() {
  const version = employeeSwitchEpoch.value
  try {
    const context = await projectContext.loadResource('access-context', () => performanceApi.getAccessContext(), 30_000)
    if (version === employeeSwitchEpoch.value) performanceContext.value = context
  } catch { if (version === employeeSwitchEpoch.value) performanceContext.value = null }
  if (version !== employeeSwitchEpoch.value) return
  if (userStore.standalone && !employeeSwitchSession.value && performanceContext.value?.subject_type !== 'PORTAL_USER') {
    switchCapability.value = null
    return
  }
  try {
    const capability = await identitySwitchApi.capability()
    if (version === employeeSwitchEpoch.value) switchCapability.value = capability
  } catch { if (version === employeeSwitchEpoch.value) switchCapability.value = null }
}
async function restoreIdentity() {
  employeeSwitchTransitioning.value = true
  const previous = employeeSwitchSession.value
  clearEmployeeSwitch()
  try {
    if (previous) {
      try { await identitySwitchApi.end(previous.session_id) }
      catch { employeeSwitchNotice.value = '本页已恢复本人；服务端会话结束未确认，请勿继续使用旧会话' }
    }
    await router.replace('/performance/workbench')
  } finally {
    employeeSwitchTransitioning.value = false
  }
}
watch([employeeSwitchEpoch, employeeSwitchTransitioning], () => {
  if (employeeSwitchTransitioning.value) return
  projectContext.resetIdentity()
  performanceContext.value = null
  void refreshIdentity()
})
watch([isReferenceDetail, employeeSwitchEpoch, employeeSwitchTransitioning], () => {
  if (isReferenceDetail.value && !employeeSwitchTransitioning.value) void projectContext.ensureNavigation().catch(() => {})
}, { immediate: true })
watch([() => projectContext.navigation, () => route.path], () => {
  if (isReferenceDetail.value || !projectContext.navigation || projectContext.navigationLoading) return
  const routeTab = tabs.value.find(tab => route.path === tab.path || route.path.startsWith(`${tab.path}/`))
  if (routeTab && !visibleTabs.value.some(tab => tab.key === routeTab.key)) void router.replace('/performance/workbench')
})
onMounted(() => void refreshIdentity())

</script>

<style scoped>
:global(html:has(.performance-app)) { scrollbar-gutter: auto; }
.identity-switch-banner { display: flex; gap: var(--spacing-3); justify-content: space-between; align-items: center; flex-wrap: wrap; padding: var(--spacing-3) var(--spacing-4); background: var(--color-warning-light); color: var(--color-text-primary); font-size: var(--font-size-sm); }
.performance-app {
  height: 100vh;
  flex-direction: column;
  background: var(--performance-page-surface);
}
.performance-header {
  position: sticky;
  top: 0;
  z-index: var(--z-index-topbar);
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex: none;
  height: var(--layout-topbar-height);
  padding: 0 var(--spacing-4);
  box-sizing: border-box;
  border-bottom: 0;
  background: var(--color-bg-card);
  font-family: var(--performance-ui-font-family);
  font-size: var(--font-size-md);
  font-weight: var(--font-weight-normal);
  line-height: var(--line-height-base);
  box-shadow: var(--performance-app-header-shadow);
}
.header-left,
.header-right {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 0;
}
.performance-tabs {
  display: flex;
  flex: 0 0 auto;
  min-width: 0;
  margin-inline: var(--spacing-4);
}
.tab-button {
  position: relative;
  height: var(--layout-topbar-height);
  padding: 0 var(--spacing-4);
  border: 0;
  background: transparent;
  color: var(--color-text-regular);
  cursor: pointer;
  font-family: inherit;
  font-size: var(--font-size-lg);
  font-weight: var(--font-weight-normal);
  line-height: var(--layout-topbar-height);
  white-space: nowrap;
}
.tab-button:hover,
.tab-button.active {
  color: var(--color-action-primary-hover);
}
.tab-button.active {
  font-weight: var(--font-weight-medium);
}
.tab-button.active::after {
  content: '';
  position: absolute;
  bottom: 0;
  inset-inline: var(--spacing-4);
  height: var(--performance-workbench-tab-ink-height);
  border-radius: var(--performance-workbench-tab-radius) var(--performance-workbench-tab-radius) 0 0;
  background: currentColor;
}
.user-name {
  color: var(--color-text-secondary);
  font-size: var(--font-size-sm);
}
.user-trigger {
  display: inline-flex;
  align-items: center;
  gap: var(--spacing-2);
  border: 0;
  background: transparent;
  color: var(--color-text-secondary);
  cursor: pointer;
  font: inherit;
}
.performance-body {
  flex: 1;
  min-height: 0;
}
.performance-aside {
  border-right: var(--ui-control-border-width) solid var(--color-border);
  background: var(--color-bg-card);
  padding: var(--font-size-md) 0;
  overflow-y: auto;
}
.aside-title {
  padding: 0 var(--spacing-5) var(--spacing-25);
  color: var(--color-text-secondary);
  font-size: var(--font-size-xs);
  font-weight: 700;
}
.menu-item {
  padding: calc(var(--spacing-2) + var(--ui-control-border-width)) var(--spacing-5);
  border-left: calc(2 * var(--ui-control-border-width)) solid transparent;
  color: var(--color-text-regular);
  cursor: pointer;
  font-size: var(--font-size-md);
}
.menu-item:hover {
  background: var(--color-bg-hover);
  color: var(--color-primary);
}
.menu-item.active {
  border-left-color: var(--color-primary);
  background: var(--color-primary-light);
  color: var(--color-primary);
  font-weight: 700;
}
.performance-main {
  display: flex;
  flex: 1;
  min-width: 0;
  min-height: 0;
  padding: 0;
  overflow-y: auto;
  scrollbar-gutter: stable;
  background: var(--performance-page-surface);
}
.workbench-main-scroll::-webkit-scrollbar { width: var(--performance-workbench-scrollbar-size); height: var(--performance-workbench-scrollbar-size); }
.reference-main { scrollbar-gutter: stable both-edges; }
.review-main {
  min-height: 0;
  overflow: hidden;
  scrollbar-gutter: auto;
}
@media (max-width: 56.25em) {
  .performance-header { padding-inline: var(--font-size-md); }
  .performance-tabs {
    overflow-x: auto;
    max-width: calc(100vw - var(--performance-app-header-compact-nav-reserve));
  }
  .performance-aside {
    width: var(--performance-app-compact-aside-width) !important;
  }
}
@media (max-width: 40em) {
  .performance-header { padding-inline: var(--spacing-25); }
  .header-left { overflow: hidden; }
  .header-right { flex: 0 0 auto; }
  .performance-tabs { margin-inline: var(--spacing-2); }
  .tab-button { padding-inline: var(--spacing-25); font-size: var(--font-size-md); }
  .tab-button.active::after { inset-inline: var(--spacing-25); }
}
</style>
