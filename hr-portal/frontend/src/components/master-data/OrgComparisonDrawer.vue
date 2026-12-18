<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { treesApi, type CcCandidate, type TreeComparison } from '@/api/data'
import PermissionButton from '@/components/PermissionButton.vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiDrawerShell from '@/components/ui/UiDrawerShell.vue'
import UiTable from '@/components/ui/UiTable.vue'

const props = defineProps<{ dimension: 'org' | 'cost_center' }>()
const center = props.dimension === 'cost_center'
const label = center ? '成本中心' : '组织'
const emit = defineEmits<{ close: [] }>()
const panel = ref<HTMLElement>()
const current = shallowRef<TreeComparison>()
let baseline: TreeComparison | undefined
let disposed = false
const pending = ref(false)
const problem = ref('')
const first = ref(true)
const candidateMode = ref(false)
const batch = shallowRef<CcCandidate>()
const columns = computed(() => [
  { key: 'target', label: '对象', width: 150 }, { key: 'field', label: '核对项', width: 160 },
  { key: 'before', label: candidateMode.value ? '现树 / 现行授权' : '存储值 / 首次读取', minWidth: 180 },
  { key: 'after', label: candidateMode.value ? '写前候选 / 父链推导' : '父链推导 / 本次读取', minWidth: 180 },
])
const displayId = (id: string | null) => id?.startsWith('new:') ? `${id.slice(4)}（ID 待分配）` : id
const source = (node: TreeComparison['nodes'][number]) => node.source_mode === 'local' ? '本地维护' : '外部托管'
const fieldSummary = computed(() => {
  const fields = batch.value?.source_fields
  if (!fields?.length) return ''
  const parent = fields.includes('parent_code'), active = fields.includes('is_active')
  const labels = ['编码', '名称', ...(parent ? ['上级编码'] : []), ...(active ? ['启停状态'] : [])]
  const retained = parent && active ? '' : parent ? '存续节点保留现有启停状态，新增默认启用。'
    : active ? '存续节点保留现有上级，新增默认挂根。' : '存续节点保留现有上级和启停状态，新增默认挂根并启用。'
  return `来源字段：${labels.join('、')}。${retained}本地中心保留原有属性，路径按候选父链重算。`
})
const localCount = computed(() => current.value?.nodes.filter(n => n.source_mode === 'local').length ?? 0)

async function load(candidate = false) {
  if (pending.value) return
  panel.value?.focus({ preventScroll: true })
  pending.value = true
  if (candidate || candidateMode.value) baseline = undefined
  candidateMode.value = candidate
  batch.value = undefined
  current.value = undefined
  problem.value = ''
  try {
    if (candidate) {
      const result = await treesApi.ccCandidate()
      if (disposed) return
      first.value = false
      baseline = result.baseline
      batch.value = result
      current.value = result.candidate
      return
    }
    const data = await (center ? treesApi.ccComparison() : treesApi.orgComparison())
    if (disposed) return
    first.value = !baseline
    baseline ??= data
    current.value = data
  } catch (cause: any) {
    if (disposed) return
    baseline = undefined
    const status = cause?.response?.status
    if (center && status === 409 && cause.response.data?.detail === '成本中心上级编码不存在或与父链不符，停止对照') {
      problem.value = '成本中心上级编码不存在或与父链不符，已停止对照。请核对流程编排中的上级编码。'
      return
    }
    if (candidate) {
      const detail = cause.response?.data?.detail
      problem.value = status === 403 ? '无权读取候选批次，已清除对照数据。'
        : status !== 409 ? '候选读取失败，请重试。'
        : detail === '尚未核准成本中心候选流程' ? '尚未核准成本中心候选流程，未请求来源。'
        : detail === '候选上级编码无法独立解析' ? '候选上级编码不存在，请核对完整批次和本地中心。'
        : '候选批次无法核验，请检查流程配置、完整性和父链。'
      return
    }
    problem.value = status === 403 ? `无权查看全部${label}范围，已清除对照数据。`
      : status === 409 ? `${label}树结构异常，无法对照。请核对根节点、父链和层级。` : '读取失败，请重新对照。'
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
    if (n.ambiguous) add(code, '路径歧义', batch.value ? old?.path ?? null : n.path, `核对上级 ID：${displayId(n.parent_id) ?? '—'}`)
    if (!batch.value) {
      add(code, '路径', n.path, n.expected_path)
      range(code, '含自身的启用范围', n.legacy, n.projected)
    } else if (old) range(code, '含自身的启用范围', old.legacy, n.projected)
    if (oldCodes.has(n.id)) add(`ID ${n.id}`, '编码变化', oldCodes.get(n.id)!, code)
    if (!old) add(code, '新增节点', null, batch.value ? `${n.path} · ${n.active ? '启用' : '停用'} · ID 待分配` : n.id)
    else if (!first.value) {
      add(code, '存续 ID', old.id, n.id)
      if (center) {
        add(code, '名称变化', old.name ?? null, n.name ?? null)
        add(code, '维护来源变化', source(old), source(n))
        if (!batch.value) range(code, '现行路径范围变化', old.legacy, n.legacy)
      }
      add(code, '上级 ID 变化', old.parent_id, displayId(n.parent_id))
      add(code, '路径变化', old.path, n.path)
      add(code, '层级变化', old.level, n.level)
      add(code, '启停状态', old.active ? '启用' : '停用', n.active ? '启用' : '停用')
      if (!batch.value) range(code, '父链范围变化', old.projected, n.projected)
    }
    oldNodes.delete(code)
  }
  for (const n of oldNodes.values()) add(n.code, batch.value ? '来源缺行' : '节点消失', n.id, null)
  if (!batch.value) add(`独立${label}标签`, '并集差异账号数变化', baseline.changed_users, data.changed_users)
  const oldTags = new Map(baseline.tags.map(t => [t.id, t]))
  const rule = (t: TreeComparison['tags'][number]) => `${t.mixed ? '组合' : '独立'} · ${t.unlimited ? '不限' : t.selections.map(s => s.replace(/:1$/, '（含下级）').replace(/:0$/, '')).join('、') || '空'}`
  for (const tag of data.tags) {
    const target = `标签 #${tag.id}`, old = oldTags.get(tag.id)
    if (tag.invalid) add(target, '引用失效或冲突', rule(tag), '需复核')
    range(target, `${label}段授权`, tag.legacy, tag.projected)
    if (!old) add(target, `新增${label}段`, null, rule(tag))
    else if (!first.value) {
      if (old.invalid && !tag.invalid) add(target, '引用状态变化', '需复核', '可解析')
      add(target, `${label}段规则变化`, rule(old), rule(tag))
      range(target, '现行授权变化', old.legacy, tag.legacy)
      if (center && !batch.value) range(target, '父链授权变化', old.projected, tag.projected)
    }
    oldTags.delete(tag.id)
  }
  for (const t of oldTags.values()) add(`标签 #${t.id}`, `${label}段消失`, rule(t), null)
  return rows
})

onMounted(load)
onBeforeUnmount(() => { disposed = true; baseline = undefined })
</script>

<template>
  <UiDrawerShell :model-value="true" :title="`${label}树只读对照`" width="75vw" @close="emit('close')">
    <section ref="panel" class="comparison" tabindex="-1">
      <div class="comparison__actions">
        <strong role="status">{{ pending ? (candidateMode ? '正在读取流程编排写前候选…' : `正在核验权限和${label}树…`) : problem || (batch ? '现树与写前候选对照' : first ? '首次读取 · 当前树校验' : `与打开时的${label}树对照`) }}</strong>
        <PermissionButton menu="system.scopes" op="V" :disabled="pending" @click="load()">{{ candidateMode ? '返回现树' : '重新对照' }}</PermissionButton>
        <PermissionButton v-if="center" menu="ucp.pipelines" op="U" :disabled="pending" @click="load(true)">读取写前候选</PermissionButton>
      </div>
      <template v-if="current">
        <p v-if="batch">流程版本 {{ batch.version }} · 来源 {{ batch.source_count }} 行 · {{ new Date(batch.read_at).toLocaleString() }} · 本次读取编号 {{ batch.batch }}</p>
        <p v-if="fieldSummary">{{ fieldSummary }}</p>
        <p v-if="!current.nodes.length">暂无{{ label }}节点，无法核对树结构。</p>
        <p v-else>本次核对 {{ current.nodes.length }} 个节点（含技术根）、{{ current.tags.length }} 个{{ label }}标签。按账号合并独立{{ label }}标签后，{{ current.changed_users }} 个账号的{{ batch ? '现行范围与候选范围' : '路径范围与父链范围' }}不同。</p>
        <p v-if="center && current.nodes.length">外部托管 {{ current.nodes.length - localCount }} 个，本地维护 {{ localCount }} 个。技术根不参与业务路径，不可授权。</p>
        <p>仅核对{{ label }}段，不代表人员明细权限。范围列只列变化的编码：− 移出，+ 新增。</p>
        <p v-if="batch" class="comparison__note">来源缺行不代表删除。新增节点尚未分配 ID。仅预览差异，不写树、不改标签、不切换授权。</p>
        <p v-else class="comparison__note">关闭或读取失败会清除基线。当前仅校验现树，不能据此切换授权输入。</p>
        <UiTable v-if="differences.length" :columns="columns" :rows="differences" :aria-label="`${label}差异`" :sticky-header-top="0">
          <template #cell="{ value }"><span class="comparison__cell">{{ value }}</span></template>
        </UiTable>
        <p v-else-if="current.nodes.length">本次可核对项未发现差异。</p>
      </template>
      <UiButton v-if="problem" @click="emit('close')">返回管理单元</UiButton>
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
