<template>
  <el-container class="portal-layout" style="height: 100vh; flex-direction: column">
    <!-- 顶部一级导航：应用切换 + 品牌 + tabs -->
    <div class="app-header">
      <div class="header-left">
        <AppSwitcher current="portal" />
        <AppBrand app-key="portal" label="HR Portal" />
      </div>
      <nav ref="topTabs" class="top-tabs" aria-label="主导航">
        <UiButton
          v-for="g in tabGroups"
          :key="g.id"
          variant="link"
          class="tab-item"
          :class="{ active: activeTabId === g.id }"
          :aria-current="activeTabId === g.id ? 'true' : undefined"
          @click="onTabClick(g)"
        >
          {{ g.label }}
        </UiButton>
      </nav>
      <div class="header-right">
        <el-dropdown trigger="click" @command="handleCommand">
          <UiButton class="user-trigger" variant="link" :aria-label="userStore.user?.display_name ? `${userStore.user.display_name}，账号菜单` : '账号菜单'">
            <UiPersonAvatar v-bind="personAvatarProps(userStore.user)" size="var(--ui-person-avatar-account-size)" />
            <span class="user-name">{{ userStore.user?.display_name }}</span>
          </UiButton>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item disabled>{{ userStore.roles.join(' / ') || '无角色' }}</el-dropdown-item>
              <el-dropdown-item v-if="mcpEnabled" command="settings" divided>个人设置</el-dropdown-item>
              <el-dropdown-item command="changePassword" divided>修改密码</el-dropdown-item>
              <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </div>

    <!-- 二级布局：左侧二三级菜单 + 右侧内容 -->
    <el-container style="flex: 1; min-height: 0">
      <el-aside v-if="!hideAside && visibleLeftMenu.length" width="var(--layout-sidebar-width)" class="app-aside">
        <template v-for="grp in visibleLeftMenu" :key="grp.id">
          <!-- 二级分组（无子集时直接当叶子）-->
          <template v-if="grp.children.length">
            <div class="group-title">{{ grp.label }}</div>
            <div
              v-for="c in grp.children"
              :key="c.id"
              class="leaf-item"
              :class="{ active: isLeafActive(c) }"
              @click="router.push(c.routePath)"
            >
              {{ c.label }}
            </div>
          </template>
          <template v-else>
            <div
              class="leaf-item leaf-item--single"
              :class="{ active: isLeafActive(grp) }"
              @click="router.push(grp.routePath)"
            >
              {{ grp.label }}
            </div>
          </template>
        </template>
      </el-aside>

      <el-main class="app-main">
        <router-view />
      </el-main>
    </el-container>
    <GlobalAiAssistant />
    <McpAccessDialog v-if="mcpEnabled && (settingsOpen || requestId)" :key="requestId" :request-id="requestId" @close="closeSettings" />
  </el-container>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useUserStore } from '@/stores/user'
import { ElMessageBox, ElMessage } from 'element-plus'
import UiButton from '@/components/ui/UiButton.vue'
import UiPersonAvatar from '@/components/ui/UiPersonAvatar.vue'
import { personAvatarProps } from '@/components/ui/personAvatar'
import { authApi } from '@/api/auth'
import { MENU_ROUTE_MAP } from '@/constants/menuRoutes'
import { APP_TOP_TAB_CODES } from '@/constants/appCatalog'
import McpAccessDialog from '@/components/mcp/McpAccessDialog.vue'
import GlobalAiAssistant from '@/components/GlobalAiAssistant.vue'
import AppSwitcher from '@/components/app-switcher/AppSwitcher.vue'
import AppBrand from '@/components/app-switcher/AppBrand.vue'
import { PASSWORD_POLICY_HINT, validatePasswordPolicy } from '@/utils/passwordPolicy'
import { shouldHideAppAside } from '@/utils/layoutVisibility'

const router = useRouter()
const route = useRoute()
const userStore = useUserStore()
const mcpEnabled = import.meta.env.VITE_MCP_SANDBOX === '022-synthetic'
const settingsOpen = ref(false)
const requestId = computed(() => mcpEnabled && typeof route.query.mcp_request === 'string' ? route.query.mcp_request : undefined)
function closeSettings() {
  settingsOpen.value = false
  if (requestId.value) router.replace({ query: { ...route.query, mcp_request: undefined } })
}

interface LeafMenu {
  id: number
  code: string
  label: string
  routePath: string
}
interface GroupMenu extends LeafMenu {
  children: LeafMenu[]
}
interface TabMenu extends LeafMenu {
  children: GroupMenu[]
}

/** 把后端三层菜单结构组织成 TabMenu[]；应用级一级 Tab（绩效/人力）收敛到左上角应用弹窗，不在顶部导航展示 */
const tabGroups = computed<TabMenu[]>(() => {
  return userStore.topMenus
    .filter((tab) => !APP_TOP_TAB_CODES.includes(tab.code))
    .map((tab) => {
    const groups = userStore.childrenOf(tab.id).map<GroupMenu>((g) => {
      const leaves = userStore.childrenOf(g.id).map<LeafMenu>((leaf) => ({
        id: leaf.id,
        code: leaf.code,
        label: leaf.label,
        routePath: MENU_ROUTE_MAP[leaf.code] ?? '/home',
      }))
      return {
        id: g.id,
        code: g.code,
        label: g.label,
        routePath: MENU_ROUTE_MAP[g.code] ?? '/home',
        children: leaves,
      }
    })
    return {
      id: tab.id,
      code: tab.code,
      label: tab.label,
      routePath: MENU_ROUTE_MAP[tab.code] ?? '/home',
      children: groups,
    }
  })
})

function tabContainsMenuCode(tab: TabMenu, code: string) {
  return tab.code === code
    || tab.children.some((g) => g.code === code || g.children.some((leaf) => leaf.code === code))
}

/** 当前激活的 tab：优先根据 menuCode 反查，动态路由再回退到 path 匹配 */
const activeTabId = computed(() => {
  const code = route.meta.menuCode as string | null | undefined
  if (code) {
    const tab = tabGroups.value.find((item) => tabContainsMenuCode(item, code))
    if (tab) return tab.id
  }
  for (const tab of tabGroups.value) {
    for (const g of tab.children) {
      if (g.routePath === route.path) return tab.id
      for (const leaf of g.children) {
        if (leaf.routePath === route.path) return tab.id
      }
    }
  }
  return tabGroups.value[0]?.id ?? null
})

const topTabs = ref<HTMLElement | null>(null)
function keepActiveTabVisible() {
  topTabs.value?.querySelector('.tab-item.active')?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
}
watch([topTabs, activeTabId], keepActiveTabVisible, { flush: 'post' })
onMounted(() => window.addEventListener('resize', keepActiveTabVisible))
onBeforeUnmount(() => window.removeEventListener('resize', keepActiveTabVisible))

const hideAside = computed(() => shouldHideAppAside(route.meta))

/** 当前 tab 下的左侧菜单（二级分组 + 三级叶子）*/
const leftMenu = computed<GroupMenu[]>(() => {
  if (hideAside.value) return []
  const tab = tabGroups.value.find((t) => t.id === activeTabId.value)
  if (!tab) return []
  return tab.children
})

/**
 * 叶子高亮判断：
 * 1) 优先用 menuCode 严格匹配（不同菜单即使误映射到同一 path 也只高亮一个）
 * 2) 兜底用 routePath 匹配（处理动态路由没有 menuCode 的场景）
 */
function isLeafActive(leaf: LeafMenu): boolean {
  const currentCode = route.meta.menuCode as string | null | undefined
  if (currentCode && leaf.code === currentCode) return true
  if (leaf.routePath && leaf.routePath === route.path) return true
  return false
}

// UCP 导航重构：基于用户实际权限聚合判断，7 项四字菜单
const UCP_MENU_AGGREGATION: Record<string, string[]> = {
  'ucp.systems': ['ucp.systems'],
  'ucp.connector_catalog': ['ucp.connector_catalog'],
  'ucp.pipelines': ['ucp.pipelines'],
  'ucp.executions': ['ucp.executions'],
  'ucp.events': ['ucp.events'],
  'ucp.monitor': ['ucp.monitor'],
  'ucp.scenarios': ['ucp.scenarios', 'ucp.oa_sync', 'ucp.external_accounts'],
  'ucp.assets': ['ucp.assets', 'ucp.governance'],
}
const visibleLeftMenu = computed<GroupMenu[]>(() => {
  const userCodes = new Set(userStore.menus.map(m => m.code))
  return leftMenu.value.filter((g) => {
    if (!g.code.startsWith('ucp.')) return true
    if (g.code.endsWith('_group')) return false
    const required = UCP_MENU_AGGREGATION[g.code]
    if (!required) return false
    return required.some(code => userCodes.has(code))
  })
})

function onTabClick(tab: TabMenu) {
  // 如果该 tab 有自己的首页路由（如 /warehouse），直接跳转
  if (tab.routePath && tab.routePath !== '/home') {
    router.push(tab.routePath)
    return
  }
  // 否则跳到该 tab 下第一个可达的叶子或分组
  const firstGroup = tab.children[0]
  if (!firstGroup) return
  const firstLeaf = firstGroup.children[0]
  if (firstLeaf) {
    router.push(firstLeaf.routePath)
  } else {
    router.push(firstGroup.routePath)
  }
}

async function handleCommand(cmd: string) {
  if (cmd === 'settings' && mcpEnabled) {
    settingsOpen.value = true
  } else if (cmd === 'logout') {
    try {
      await ElMessageBox.confirm('确定退出登录？', '提示', {
        type: 'warning',
        confirmButtonText: '退出',
        cancelButtonText: '取消',
      })
    } catch {
      return
    }
    await userStore.logout()
    router.push('/login')
  } else if (cmd === 'changePassword') {
    try {
      const { value: oldPwd } = await ElMessageBox.prompt(
        '请输入当前密码',
        '修改密码',
        { inputType: 'password', confirmButtonText: '下一步' }
      )
      const { value: newPwd } = await ElMessageBox.prompt(
        `请输入新密码（${PASSWORD_POLICY_HINT}）`,
        '修改密码',
        { inputType: 'password', confirmButtonText: '提交' }
      )
      const passwordError = validatePasswordPolicy(newPwd)
      if (passwordError) {
        ElMessage.warning(passwordError)
        return
      }
      await authApi.changePassword(oldPwd, newPwd)
      ElMessage.success('密码已更新')
    } catch (e: any) {
      if (e === 'cancel' || e?.message === 'cancel') return
      ElMessage.error(e?.response?.data?.detail || '修改失败')
    }
  }
}
</script>

<style scoped>
.app-header {
  position: sticky;
  top: 0;
  z-index: var(--z-index-topbar);
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex: none;
  height: var(--layout-topbar-height);
  padding-inline: var(--spacing-4);
  box-sizing: border-box;
  background: var(--color-bg-card);
  font: var(--font-weight-normal) var(--font-size-md)/var(--line-height-base) var(--performance-ui-font-family);
  box-shadow: var(--performance-app-header-shadow);
}
.header-left,
.header-right {
  display: flex;
  align-items: center;
  min-width: 0;
}
.header-left, .header-right { flex: none; }
.top-tabs {
  display: flex;
  flex: 1;
  min-width: 0;
  margin-inline: var(--spacing-4);
  overflow-x: auto;
  scrollbar-width: none;
}
.top-tabs .tab-item {
  position: relative;
  flex: none;
  height: var(--layout-topbar-height);
  padding-inline: var(--spacing-4);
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
.top-tabs .tab-item:hover,
.top-tabs .tab-item.active { color: var(--color-action-primary-hover); }
.top-tabs .tab-item.active { font-weight: var(--font-weight-medium); }
.tab-item.active::after {
  content: '';
  position: absolute;
  bottom: 0;
  inset-inline: var(--spacing-4);
  height: var(--performance-workbench-tab-ink-height);
  border-radius: var(--performance-workbench-tab-radius) var(--performance-workbench-tab-radius) 0 0;
  background: currentColor;
}
.header-right .user-trigger {
  height: var(--ui-person-avatar-account-size);
  border-radius: var(--control-radius);
  color: var(--color-text-secondary);
  font: inherit;
}
.user-trigger :deep(.performance-button__content) { gap: var(--spacing-2); }
.header-right .user-trigger:hover { background: var(--color-bg-hover); }
.tab-item:focus-visible,
.user-trigger:focus-visible {
  outline: var(--ui-control-border-width) solid var(--control-focus-border);
  outline-offset: calc(-1 * var(--ui-control-border-width));
}
.user-name {
  max-width: min(25vw, var(--layout-sidebar-width));
  overflow: hidden;
  font-size: var(--font-size-sm);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.app-main {
  min-width: 0;
  padding: 0;
  overflow-y: auto;
  background: var(--ui-page-background);
}
.portal-layout:has(.report-list-page) :deep(.global-ai-trigger) {
  right: var(--spacing-1);
  bottom: calc(2 * var(--ui-surface-padding) + var(--ui-pagination-height) + var(--spacing-2));
  width: var(--spacing-8);
  height: var(--spacing-8);
}
@media (max-width: 40em) {
  .app-header { display: grid; grid-template-columns: minmax(0, 1fr) auto; height: auto; padding-inline: var(--spacing-3); }
  .header-left { min-height: var(--layout-topbar-height); }
  .header-right { grid-area: 1 / 2; }
  .top-tabs { grid-column: 1 / -1; margin-inline: 0; }
  .top-tabs .tab-item { height: var(--spacing-8); padding-inline: var(--spacing-3); font-size: var(--font-size-md); line-height: var(--spacing-8); }
  .tab-item.active::after { inset-inline: var(--spacing-3); }
}

/* 左侧菜单 */
.app-aside {
  background: var(--color-bg-card);
  border-right: var(--ui-control-border-width) solid var(--color-border);
  padding: var(--spacing-3) 0;
  overflow-y: auto;
}
.group-title {
  padding: var(--spacing-3) var(--spacing-5) calc(var(--spacing-3) / 2);
  font-size: var(--font-size-xs);
  font-weight: var(--font-weight-semibold);
  color: var(--color-text-secondary);
  text-transform: uppercase;
}
.leaf-item {
  padding: var(--spacing-2) var(--spacing-5) var(--spacing-2) var(--spacing-7);
  font-size: var(--font-size-md);
  color: var(--color-text-regular);
  cursor: pointer;
  transition: color var(--duration-fast), background-color var(--duration-fast);
  border-left: calc(2 * var(--ui-control-border-width)) solid transparent;
}
.leaf-item--single {
  padding-left: var(--spacing-5);
}
.leaf-item:hover {
  background: var(--color-bg-hover);
  color: var(--color-primary);
}
.leaf-item.active {
  background: var(--color-primary-light);
  color: var(--color-primary);
  border-left-color: var(--color-primary);
  font-weight: var(--font-weight-medium);
}
</style>
