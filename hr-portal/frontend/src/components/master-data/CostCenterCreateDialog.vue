<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import UiDialogShell from '@/components/ui/UiDialogShell.vue'
import PermissionButton from '@/components/PermissionButton.vue'
import UiCheckbox from '@/components/ui/UiCheckbox.vue'
import { treesApi, type CostCenterChanges, type TreeNode } from '@/api/data'
import { useUserStore } from '@/stores/user'

const props = defineProps<{
  modelValue: boolean
  mode?: 'create' | 'edit' | 'addChild'
  initial?: { id: number; name: string; code: string; parent_id: number | null }
}>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; created: [node: TreeNode]; updated: [node: TreeNode]; invalidated: [reason: string] }>()
const store = useUserStore()
const name = ref(''), code = ref(''), parentId = ref<number | undefined>()
const nodes = shallowRef<TreeNode[]>([])
const pending = ref(false), loading = ref(false), error = ref(''), parentError = ref('')
const nameError = ref(''), codeError = ref('')
let generation = 0
onBeforeUnmount(() => { ++generation })
const title = computed(() => props.mode === 'edit' ? '编辑成本中心' : props.mode === 'addChild' ? '添加子成本中心' : '新建成本中心')
const canCreate = computed(() => store.hasOp('people.cost_center', props.mode === 'edit' ? 'U' : 'C'))
const active = ref(false)
const original = shallowRef<TreeNode>()
function writable(key: keyof CostCenterChanges) {
  return props.mode !== 'edit' || original.value?.editable_fields?.includes(key) === true
}
const changes = computed(() => {
  const node = original.value
  const body: CostCenterChanges = {}
  if (!node) return body
  if (writable('name') && name.value.trim() !== node.name) body.name = name.value.trim()
  if (writable('parent_id') && (parentId.value ?? null) !== node.parent_id) body.parent_id = parentId.value ?? null
  if (writable('is_active') && active.value !== node.is_active) body.is_active = active.value
  return body
})
const disabled = computed(() => !props.modelValue || pending.value || loading.value || !nodes.value.length || !canCreate.value
  || (props.mode === 'edit' && !Object.keys(changes.value).length)
  || (props.mode === 'addChild' && parentId.value == null))
const parentOptions = computed(() => {
  const walk = (list: TreeNode[], blocked = false): any[] => list.map(node => ({
    value: node.id, label: `${node.name}（${node.code}）`, disabled: blocked || !node.is_active || node.id === original.value?.id || !Number.isSafeInteger(node.id),
    children: walk(node.children, blocked || !node.is_active || node.id === original.value?.id),
  }))
  return walk(nodes.value)
})
function message(cause: any) {
  const status = cause?.response?.status
  if (status === 403) return '维护权限或范围已变化，请重新打开目录。'
  if (status === 409) return cause.response.data?.detail === '成本中心编码已存在'
    ? '成本中心编码已存在' : '成本中心存在冲突，请核对上级、名称及目录状态。'
  if (status === 422) return '请核对上级成本中心、名称及层级限制。'
  return '操作失败，请稍后重试。'
}
const invalidated = ref(false)
function invalidate(reason: string) {
  invalidated.value = true
  nodes.value = []
  clearEdit()
  parentId.value = undefined
  parentError.value = reason
  emit('invalidated', reason)
}
function clearEdit() {
  original.value = undefined
  if (props.mode === 'edit') {
    name.value = code.value = ''
    active.value = false
  }
}
function findCurrent(list: TreeNode[]): TreeNode | undefined {
  for (const node of list) {
    if (node.id === props.initial?.id) return node
    const found = findCurrent(node.children)
    if (found) return found
  }
}
async function loadParents() {
  const current = ++generation
  clearEdit()
  invalidated.value = false
  loading.value = true; parentError.value = ''; nodes.value = []; parentId.value = undefined
  try {
    const data = await treesApi.costCenterDirectory(true)
    if (current === generation) {
      const initial = props.initial
      if (props.mode === 'edit') {
        const node = findCurrent(data.tree)
        if (!node?.editable_fields?.length || !Number.isSafeInteger(node.id) || node.code !== initial?.code || !canCreate.value) {
          invalidate('当前成本中心已失效或不允许编辑，请刷新页面。')
          return
        }
        original.value = node
        name.value = node.name
        code.value = node.code
        active.value = node.is_active
        parentId.value = node.parent_id ?? undefined
        nodes.value = data.tree
        return
      }
      if (data.can_create_local !== true || !data.tree.length) {
        invalidate('当前成本中心目录仅可查看，请刷新页面。')
        return
      }
      if (props.mode === 'addChild') {
        const active = (list: TreeNode[]): boolean => list.some(node => node.is_active && (node.id === initial?.id || active(node.children)))
        if (!active(data.tree)) {
          parentError.value = '上级成本中心已失效，请重新选择。'
          return
        }
      }
      nodes.value = data.tree
      parentId.value = props.mode === 'addChild'
        ? initial?.id
        : initial?.parent_id ?? undefined
    }
  } catch (cause: any) {
    if (current !== generation) return
    if ([403, 409].includes(cause?.response?.status)) invalidate(message(cause))
    else parentError.value = message(cause)
  } finally { if (current === generation) loading.value = false }
}
watch(() => props.modelValue, opened => {
  ++generation
  pending.value = false
  if (!opened) {
    nodes.value = []
    parentId.value = undefined
    return
  }
  const initial = props.initial
  // 添加子：名称/编码是新建子节点的填写项，置空；仅上级带出当前节点
  name.value = props.mode === 'addChild' ? '' : (initial?.name ?? '')
  code.value = props.mode === 'addChild' ? '' : (initial?.code ?? '')
  error.value = ''; nameError.value = ''; codeError.value = ''
  loadParents()
}, { immediate: true })
async function save() {
  if (disabled.value) return
  name.value = name.value.trim()
  if (props.mode === 'create' || props.mode === 'addChild') code.value = code.value.trim()
  nameError.value = !name.value ? '请输入成本中心名称' : name.value.length > 255 ? '名称不能超过255个字符' : ''
  codeError.value = props.mode === 'edit' ? '' : !code.value ? '请输入成本中心编码' : code.value.length > 64 ? '编码不能超过64个字符' : ''
  if (nameError.value || codeError.value) return
  const current = generation
  pending.value = true; error.value = ''
  try {
    if (props.mode === 'edit') {
      if (!original.value) return
      const node = await treesApi.updateCostCenter(original.value.id, changes.value)
      if (current !== generation) return
      emit('updated', node)
    } else {
      const node = await treesApi.createCostCenter({ name: name.value, code: code.value, parent_id: parentId.value ?? null })
      if (current !== generation) return
      emit('created', node)
    }
    emit('update:modelValue', false)
  } catch (cause: any) {
    if (current !== generation) return
    const detail = message(cause)
    if (cause?.response?.status === 403) invalidate(detail)
    else if (detail === '成本中心编码已存在' && props.mode !== 'edit') codeError.value = detail
    else error.value = detail
  } finally { if (current === generation) pending.value = false }
}
</script>

<template>
  <UiDialogShell :model-value="modelValue" :title="title" :loading="pending" dialog-class="cost-center-create" @update:model-value="emit('update:modelValue', $event)">
    <form id="cost-center-create-form" class="cost-center-form" novalidate @submit.prevent="save">
      <div class="cost-center-form__item">
        <label for="cc-name" class="cost-center-form__label">名称<span class="cost-center-form__required" aria-hidden="true">*</span></label>
        <input id="cc-name" v-model="name" class="cost-center-form__input" placeholder="请输入名称" maxlength="255" required :disabled="pending || !writable('name')" :aria-invalid="Boolean(nameError)" :aria-describedby="nameError ? 'cc-name-error' : undefined" @input="nameError = ''" />
        <p v-if="nameError" id="cc-name-error" class="cost-center-form__error">{{ nameError }}</p>
      </div>
      <div class="cost-center-form__item">
        <label for="cc-code" class="cost-center-form__label">编码<span v-if="mode !== 'edit'" class="cost-center-form__required" aria-hidden="true">*</span></label>
        <input id="cc-code" v-model="code" class="cost-center-form__input" placeholder="请输入编码" maxlength="64" required :disabled="pending || mode === 'edit'" :aria-invalid="Boolean(codeError)" :aria-describedby="codeError ? 'cc-code-error' : undefined" @input="codeError = ''" />
        <p v-if="codeError" id="cc-code-error" class="cost-center-form__error">{{ codeError }}</p>
      </div>
      <div class="cost-center-form__item">
        <label for="cc-parent" class="cost-center-form__label">上级成本中心</label>
        <input v-if="mode === 'edit' && loading" id="cc-parent" class="cost-center-form__input" disabled placeholder="正在加载" />
        <el-tree-select v-else id="cc-parent" v-model="parentId" class="cost-center-form__tree" :data="parentOptions" check-strictly filterable :clearable="mode !== 'addChild'" :disabled="pending || loading || Boolean(parentError) || !writable('parent_id')" :placeholder="loading ? '正在加载' : mode === 'create' ? '不选则创建一级成本中心' : mode === 'edit' ? '不选则挂在根下' : '请选择'" popper-class="ui-dialog-tree-popper" />
        <p v-if="parentError" class="cost-center-form__error" role="alert">{{ parentError }}</p>
        <PermissionButton v-if="parentError && !invalidated" menu="people.cost_center" op="V" link @click="loadParents">重新加载成本中心树</PermissionButton>
      </div>
      <template v-if="mode === 'edit' && original && original.code !== 'root costcenter'">
        <UiCheckbox v-model="active" :disabled="pending || !writable('is_active')">启用成本中心</UiCheckbox>
        <span v-if="!writable('name')">名称由外部来源维护，其他灰显字段不可编辑。</span>
      </template>
      <p v-if="error" class="cost-center-form__error" role="alert">{{ error }}</p>
    </form>
    <template #footer>
      <div class="cost-center-form__actions">
        <PermissionButton menu="people.cost_center" op="V" :disabled="pending" @click="emit('update:modelValue', false)">取消</PermissionButton>
        <PermissionButton menu="people.cost_center" :op="mode === 'edit' ? 'U' : 'C'" type="primary" :disabled="disabled" :loading="pending" @click="save">确定</PermissionButton>
      </div>
    </template>
  </UiDialogShell>
</template>

<style scoped>
.cost-center-form { display: flex; flex-direction: column; gap: var(--ui-form-item-gap); }
.cost-center-form__item { display: flex; flex-direction: column; min-width: 0; gap: 0; }
.cost-center-form__label { display: flex; align-items: flex-start; min-height: var(--ui-form-label-height); box-sizing: border-box; padding-bottom: var(--ui-form-label-gap); gap: var(--ui-form-required-gap); color: var(--color-text-primary); font-size: var(--font-size-md); font-weight: var(--ui-form-label-weight); line-height: var(--ui-form-label-line-height); }
.cost-center-form__required, .cost-center-form__error { color: var(--color-text-danger-strong); }
.cost-center-form__input { width: 100%; height: var(--control-height); box-sizing: border-box; padding: var(--spacing-1) var(--input-padding-x); border: var(--ui-control-border-width) solid var(--control-border); border-radius: var(--ui-form-field-radius); background: var(--color-bg-card); color: var(--color-text-primary); font: inherit; font-size: var(--font-size-md); line-height: var(--input-line-height); outline: none; }
.cost-center-form__input::placeholder { color: var(--color-text-placeholder); }
.cost-center-form__input:focus { border-color: var(--control-focus-border); }
.cost-center-form__input[aria-invalid="true"] { border-color: var(--color-text-danger-strong); }
.cost-center-form__input:disabled { background: var(--color-surface-disabled); cursor: not-allowed; }
.cost-center-form__tree { width: 100%; --el-component-size: var(--control-height); --el-border-radius-base: var(--ui-form-field-radius); --el-border-color: var(--control-border); --el-color-primary: var(--control-focus-border); }
.cost-center-form__error { margin: 0; font-size: var(--font-size-sm); line-height: var(--ui-form-label-line-height); }
.cost-center-form__actions { display: flex; justify-content: flex-end; gap: var(--ui-dialog-footer-gap); }
.cost-center-form__actions :deep(.el-button) { margin: 0; min-width: var(--performance-button-min-width); height: var(--control-height); border-radius: var(--button-radius); }
</style>
