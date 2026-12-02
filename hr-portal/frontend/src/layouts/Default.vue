<template>
  <el-container style="height: 100vh; flex-direction: column">
    <!-- 顶部一级导航：应用切换 + 品牌 + tabs -->
    <div class="app-header">
      <div class="header-left">
        <AppSwitcher current="portal" />
        <AppBrand app-key="portal" label="HR Portal" />
        <nav class="top-tabs">
          <span
            v-for="g in tabGroups"
            :key="g.id"
            class="tab-item"
            :class="{ active: activeTabId === g.id }"
            @click="onTabClick(g)"
          >
            {{ g.label }}
          </span>
        </nav>
      </div>
      <div class="header-right">
        <span class="user-name">{{ userStore.user?.display_name }}</span>
        <span class="user-roles">{{ userStore.roles.join(' / ') || '无角色' }}</span>
        <el-dropdown @command="handleCommand">
          <el-button text aria-label="账号菜单">
            <UiPersonAvatar v-bind="personAvatarProps(userStore.user)" size="var(--spacing-6)" />
          </el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="changePassword">修改密码</el-dropdown-item>
              <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </div>

    <!-- 二级布局：左侧二三级菜单 + 右侧内容 -->
    <el-container style="flex: 1; min-height: 0">
      <el-aside v-if="!hideAside && visibleLeftMenu.length" width="220px" class="app-aside">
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

      <el-main style="background: var(--color-bg-page); padding: 0; overflow-y: auto">
        <router-view />
      </el-main>
    </el-container>
    <GlobalAiAssistant />
  </el-container>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useUserStore } from '@/stores/user'
import { ElMessageBox, ElMessage } from 'element-plus'
import UiPersonAvatar from '@/components/ui/UiPersonAvatar.vue'
import { personAvatarProps } from '@/components/ui/personAvatar'
import { authApi } from '@/api/auth'
import { MENU_ROUTE_MAP } from '@/constants/menuRoutes'
import { APP_TOP_TAB_CODES } from '@/constants/appCatalog'
import GlobalAiAssistant from '@/components/GlobalAiAssistant.vue'
import AppSwitcher from '@/components/app-switcher/AppSwitcher.vue'
import AppBrand from '@/components/app-switcher/AppBrand.vue'
import { PASSWORD_POLICY_HINT, validatePasswordPolicy } from '@/utils/passwordPolicy'
import { shouldHideAppAside } from '@/utils/layoutVisibility'

const router = useRouter()
const route = useRoute()
const userStore = useUserStore()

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
  if (cmd === 'logout') {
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
  z-index: 100;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 56px;
  padding: 0 16px;
  box-sizing: border-box;
  border-bottom: 0;
  background: var(--color-bg-card);
  color: rgba(0, 0, 0, 0.65);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  font-size: 14px;
  font-weight: 400;
  line-height: 21px;
  box-shadow: rgba(31, 35, 41, 0.02) 0 2px 4px -4px, rgba(31, 35, 41, 0.02) 0 4px 8px 0, rgba(31, 35, 41, 0.03) 0 4px 16px 4px;
  flex-shrink: 0;
}
.header-left {
  display: flex;
  align-items: center;
  gap: 0;
}
.top-tabs {
  display: flex;
  gap: 0;
  flex: 0 0 auto;
  min-width: 0;
  margin: 0 16px;
}
.tab-item {
  position: relative;
  height: 56px;
  padding: 0 16px;
  color: var(--color-text-regular);
  cursor: pointer;
  font-size: 16px;
  font-weight: 400;
  line-height: 56px;
  white-space: nowrap;
  transition: all 0.15s;
}
.tab-item:hover,
.tab-item.active {
  color: var(--color-primary);
}
.tab-item.active {
  font-weight: 500;
}
.tab-item.active::after {
  content: '';
  position: absolute;
  top: 53px;
  left: 50%;
  transform: translateX(-50%);
  width: 60%;
  height: 2px;
  background: var(--color-primary);
  border-radius: 1px;
}
.header-right {
  display: flex;
  align-items: center;
  gap: 12px;
}
.user-name {
  font-size: 14px;
  color: var(--color-text-primary);
}
.user-roles {
  font-size: 12px;
  color: var(--color-text-secondary);
  padding-left: 8px;
  border-left: 1px solid var(--color-border);
}

/* 左侧菜单 */
.app-aside {
  background: var(--color-bg-card);
  border-right: 1px solid var(--color-border);
  padding: 12px 0;
  overflow-y: auto;
}
.group-title {
  padding: 12px 20px 6px 20px;
  font-size: 12px;
  font-weight: 600;
  color: var(--color-text-secondary);
  text-transform: uppercase;
  letter-spacing: 0.5px;
}
.leaf-item {
  padding: 9px 20px 9px 32px;
  font-size: 14px;
  color: var(--color-text-regular);
  cursor: pointer;
  transition: all 0.15s;
  border-left: 2px solid transparent;
}
.leaf-item--single {
  padding-left: 20px;
}
.leaf-item:hover {
  background: var(--color-bg-hover);
  color: var(--color-primary);
}
.leaf-item.active {
  background: var(--color-primary-light);
  color: var(--color-primary);
  border-left-color: var(--color-primary);
  font-weight: 500;
}
</style>
