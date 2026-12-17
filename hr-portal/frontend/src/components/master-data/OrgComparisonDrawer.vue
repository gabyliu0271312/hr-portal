<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { treesApi, type OrgComparison } from '@/api/data'
import PermissionButton from '@/components/PermissionButton.vue'
import UiDrawerShell from '@/components/ui/UiDrawerShell.vue'
import UiTable from '@/components/ui/UiTable.vue'

const emit = defineEmits<{ close: [] }>()
const panel = ref<HTMLElement>()
const current = shallowRef<OrgComparison>()
let baseline: OrgComparison | undefined
let disposed = false
const pending = ref(false)
const problem = ref('')
const first = ref(true)
const columns = [
  { key: 'target', label: '对象', width: 150 }, { key: 'field', label: '核对项', width: 160 },
  { key: 'before', label: '存储值 / 首次读取', minWidth: 180 }, { key: 'after', label: '父链推导 / 本次读取', minWidth: 180 },
]

async function load() {
  if (pending.value) return
  pending.value = true
  current.value = undefined
  problem.value = ''
  try {
    const data = await treesApi.orgComparison()
    if (disposed) return
    first.value = !baseline
    baseline ??= data
    current.value = data
  } catch (cause: any) {
    baseline = undefined
    const status = cause?.response?.status
    problem.value = status === 403 ? '无权查看全部组织范围，已清除对照数据。'
      : status === 409 ? '组织树结构异常，无法对照。请核对根节点、父链和层级。' : '读取失败，请重新对照。'
  } finally { pending.value = false }
}

const differences = computed(() => {
  const rows: { id: number; target: string; field: string; before: string; after: string }[] = []
  const data = current.value
  if (!data || !baseline) return rows
  const add = (target: string, field: string, a: string | number | null, b: string | number | null) => {
    if (a !== b) rows.push({ id: rows.length, target, field, before: String(a ?? '—'), after: String(b ?? '—') })
  }
  function range(target: string, field: string, left: string[], right: string[]) {
    const a = new Set(left), b = new Set(right)
    const removed = left.filter(x => !b.has(x)), added = right.filter(x => !a.has(x))
    if (removed.length || added.length) add(target, field, removed.map(x => `− ${x}`).join('、') || '—', added.map(x => `+ ${x}`).join('、') || '—')
  }
  const oldNodes = new Map(baseline.nodes.map(n => [n.code, n]))
  const oldCodes = new Map(baseline.nodes.map(n => [n.id, n.code]))
  for (const n of data.nodes) {
    const code = n.code, old = oldNodes.get(code)
    add(code, '路径', n.path, n.expected_path)
    range(code, '含自身的启用范围', n.legacy, n.projected)
    if (oldCodes.has(n.id)) add(`ID ${n.id}`, '编码变化', oldCodes.get(n.id)!, code)
    if (!old) add(code, '新增节点', null, n.id)
    else if (!first.value) {
      add(code, '存续 ID', old.id, n.id)
      add(code, '上级 ID 变化', old.parent_id, n.parent_id)
      add(code, '路径变化', old.path, n.path)
      add(code, '层级变化', old.level, n.level)
      add(code, '启停状态', old.active ? '启用' : '停用', n.active ? '启用' : '停用')
      range(code, '父链范围变化', old.projected, n.projected)
    }
    oldNodes.delete(code)
  }
  for (const n of oldNodes.values()) add(n.code, '节点消失', n.id, null)
  add('独立组织标签', '并集差异账号数变化', baseline.changed_users, data.changed_users)
  const oldTags = new Map(baseline.tags.map(t => [t.id, t]))
  const rule = (t: OrgComparison['tags'][number]) => `${t.mixed ? '组合' : '独立'} · ${t.unlimited ? '不限' : t.selections.map(s => s.replace(/:1$/, '（含下级）').replace(/:0$/, '')).join('、') || '空'}`
  for (const tag of data.tags) {
    const target = `标签 #${tag.id}`, old = oldTags.get(tag.id)
    if (tag.invalid) add(target, '引用失效或冲突', rule(tag), '需复核')
    range(target, '组织段授权', tag.legacy, tag.projected)
    if (!old) add(target, '新增组织段', null, rule(tag))
    else if (!first.value) {
      if (old.invalid && !tag.invalid) add(target, '引用状态变化', '需复核', '可解析')
      add(target, '组织段规则变化', rule(old), rule(tag))
      range(target, '现行授权变化', old.legacy, tag.legacy)
    }
    oldTags.delete(tag.id)
  }
  for (const t of oldTags.values()) add(`标签 #${t.id}`, '组织段消失', rule(t), null)
  return rows
})

onMounted(() => { panel.value?.focus(); void load() })
onBeforeUnmount(() => { disposed = true; baseline = undefined })
</script>

<template>
  <UiDrawerShell :model-value="true" title="组织树只读对照" width="75vw" @close="emit('close')">
    <section ref="panel" class="comparison" tabindex="-1">
      <div class="comparison__actions">
        <strong role="status">{{ pending ? '正在核验权限和组织树…' : problem || (first ? '首次读取 · 当前树校验' : '与打开时的组织树对照') }}</strong>
        <PermissionButton menu="system.scopes" op="V" :disabled="pending" @click="load">重新对照</PermissionButton>
      </div>
      <template v-if="current">
        <p v-if="!current.nodes.length">暂无组织节点，无法核对树结构。</p>
        <p v-else>本次核对 {{ current.nodes.length }} 个节点（含技术根）、{{ current.tags.length }} 个组织标签。按账号合并独立组织标签后，{{ current.changed_users }} 个账号的路径范围与父链范围不同。</p>
        <p>仅核对组织段，不代表人员明细权限。范围列只列变化的编码：− 移出，+ 新增。</p>
        <p class="comparison__note">关闭或读取失败会清除基线。尚无独立候选来源，不能据此切换授权输入。</p>
        <UiTable v-if="differences.length" :columns="columns" :rows="differences" aria-label="组织差异" :sticky-header-top="0">
          <template #cell="{ value }"><span class="comparison__cell">{{ value }}</span></template>
        </UiTable>
        <p v-else-if="current.nodes.length">本次可核对项未发现差异。</p>
      </template>
    </section>
  </UiDrawerShell>
</template>

<style scoped>
.comparison { width: 100%; min-width: 0; overflow: auto; padding: var(--spacing-6); color: var(--color-text-regular); font-size: var(--font-size-sm); }
.comparison__actions { display: flex; align-items: center; justify-content: space-between; gap: var(--spacing-3); color: var(--color-text-primary); }
.comparison p { margin: var(--spacing-2) 0; }
.comparison .comparison__note { color: var(--color-text-secondary); margin-bottom: var(--spacing-4); }
.comparison__cell { white-space: normal; overflow-wrap: anywhere; }
</style>
