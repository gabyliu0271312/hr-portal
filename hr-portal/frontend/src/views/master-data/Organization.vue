<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import OrganizationTree from '@/components/master-data/OrganizationTree.vue'
import PageTitle from '@/components/common/PageTitle.vue'
import UiSurface from '@/components/ui/UiSurface.vue'
import UiCheckbox from '@/components/ui/UiCheckbox.vue'
import UiListToolbar from '@/components/ui/UiListToolbar.vue'
import { treesApi, type TreeNode } from '@/api/data'
import { useUserStore } from '@/stores/user'

const store = useUserStore()
const canView = computed(() => store.menus.some(m => m.code === 'people.organization'))
const includeInactive = ref(false)
const keyword = ref('')
const trees = shallowRef<TreeNode[]>([])
const loading = ref(false)
const error = ref('')
let request = 0
let timer: number

async function load(background = false) {
  const current = ++request
  if (!background) {
    trees.value = []
    error.value = ''
  }
  loading.value = canView.value
  if (!canView.value) return
  try {
    const response = await treesApi.orgDirectory(includeInactive.value)
    if (current !== request) return
    trees.value = response
    error.value = ''
  } catch (cause: any) {
    if (current !== request) return
    trees.value = []
    const status = cause?.response?.status
    if (status === 403) error.value = '需要组织查看权限。'
    else if (status === 409) error.value = '组织树结构异常，暂时无法展示。请联系管理员核对。'
    else error.value = '组织目录读取失败，页面将自动重试。'
  } finally {
    if (current === request) loading.value = false
  }
}
function refresh() {
  if (!document.hidden && canView.value && !loading.value) load(true)
}
watch([canView, includeInactive, () => store.user?.id, () => JSON.stringify(store.menus)], () => load(), { immediate: true, flush: 'sync' })
onMounted(() => {
  window.addEventListener('focus', refresh)
  document.addEventListener('visibilitychange', refresh)
  timer = window.setInterval(refresh, 60_000)
})
onBeforeUnmount(() => {
  ++request
  window.clearInterval(timer)
  window.removeEventListener('focus', refresh)
  document.removeEventListener('visibilitychange', refresh)
})

const searching = computed(() => Boolean(keyword.value.trim()))
const visibleTrees = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  if (!kw) return trees.value
  function filter(nodes: TreeNode[]): TreeNode[] {
    const matches = []
    for (const node of nodes) {
      const children = filter(node.children)
      if (node.name.toLowerCase().includes(kw) || children.length) matches.push({ ...node, children })
    }
    return matches
  }
  return filter(trees.value)
})
</script>

<template>
  <div class="organization">
    <PageTitle title="组织架构" description="组织由系统同步，仅供查看。默认隐藏停用组织及其下级。" />
    <UiSurface class="organization__card">
      <el-alert v-if="!canView" title="需要组织查看权限。" type="info" :closable="false" />
      <template v-else>
        <UiListToolbar v-model:keyword="keyword" search-placeholder="搜索组织名称" search-aria-label="搜索组织名称" search-width="var(--ui-tree-search-width)" wrap>
          <template #filters>
            <UiCheckbox v-model="includeInactive">含停用组织</UiCheckbox>
          </template>
        </UiListToolbar>
        <OrganizationTree :nodes="visibleTrees" :searching="searching" :loading="loading && !trees.length && !error"
          :empty-text="error || (searching ? '未找到匹配的组织' : '暂无组织。组织由后端同步后显示在此。')" />
      </template>
    </UiSurface>
  </div>
</template>

<style scoped>
.organization {
  --ui-table-header-height: var(--ui-table-row-height);
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  min-height: 100%;
  width: 100%;
  flex: 1 0 auto;
  min-width: 0;
  padding: var(--ui-page-padding);
  background: var(--ui-page-background);
}
.organization__card {
  display: flex;
  flex-direction: column;
  flex: 0 0 auto;
  min-width: 0;
}
</style>
