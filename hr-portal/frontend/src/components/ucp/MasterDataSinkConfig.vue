<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { pipelineTemplateApi, type MasterMatch, type MasterMatchDecision, type MasterTarget, type PipelineNode } from '@/api/ucp'
import PermissionButton from '@/components/PermissionButton.vue'
import UiCheckbox from '@/components/ui/UiCheckbox.vue'
import IngestionModeSelect from '@/components/warehouse/IngestionModeSelect.vue'
import MasterFieldMatches from './MasterFieldMatches.vue'

const props = defineProps<{
  modelValue: Record<string, unknown>
  source: PipelineNode | null
  readonly: boolean
  op: 'C' | 'U'
}>()
const emit = defineEmits<{
  'update:modelValue': [config: PipelineNode['config']]
  'save-state': [state: { canSave: boolean; message: string }]
}>()
const loading = ref(false)
const matching = ref(false)
const error = ref('')
const target = ref<MasterTarget>()
const result = shallowRef<MasterMatch>()
const resourceId = computed(() => Number(props.source?.config.resource_id))
const objectId = computed(() => Number(props.source?.config.data_object_id))
const inputKey = computed(() => '${' + props.source?.id + '.result.data}')
const fields = computed(() => props.modelValue.field_map as Record<string, string> | undefined)
const key = computed(() => target.value?.fields.find(f => f.id === target.value?.key_field_id))
const mode = computed(() => target.value?.modes.find(m => m === props.modelValue.write_mode))
const legacy = computed(() => !!props.modelValue.form_key && !props.modelValue.match_state)
function required(field: MasterTarget['fields'][number]) {
  return field.required || field.id === key.value?.id
}
const selected = computed(() => {
  const item = target.value
  const cfg = props.modelValue
  const map = fields.value
  return item && cfg.form_key === item.form_key && cfg.entity_id === item.entity_id && cfg.revision === item.revision
    && cfg.input_key === inputKey.value && map && (!cfg.write_mode || mode.value)
    && (!legacy.value || (Object.entries(map).every(([id, source]) => item.fields.some(f => String(f.id) === id && f.source_field === source))
      && item.fields.every(f => !required(f) || map[f.id] === f.source_field)))
})
const stale = computed(() => target.value && Object.keys(props.modelValue).length > 0 && !selected.value)
const problem = computed(() => matching.value ? '正在匹配来源字段' : loading.value ? '正在核验接入目标' : error.value || (stale.value ? '目标或映射已失效，请重新选择接入目标。'
  : !selected.value ? '请选择接入目标' : !mode.value ? '请选择同步方式' : ''))
watch([problem, () => props.modelValue], () => emit('save-state', { canSave: !problem.value, message: problem.value }), { immediate: true })

let request = 0
onBeforeUnmount(() => ++request)
async function loadTarget() {
  const current = ++request
  target.value = undefined
  result.value = undefined
  loading.value = matching.value = false
  if (props.source?.type !== 'CONNECTOR' || !resourceId.value || !objectId.value) {
    error.value = '请按「流程起点 → 资源调用 → 接入目标」直连，并在资源调用中选择来源报表。'
    return
  }
  loading.value = true
  error.value = ''
  try {
    const items = legacy.value ? await pipelineTemplateApi.masterTargets(resourceId.value, objectId.value)
      : await pipelineTemplateApi.masterTargets(resourceId.value, objectId.value, true)
    if (current !== request) return
    const item = items.find(item => item.form_key === 'people_roster')
    if (item?.modes.length && item.fields.some(f => f.id === item.key_field_id)) target.value = item
    else error.value = Object.keys(props.modelValue).length ? '原接入目标已失效或不再获准。' : '该来源暂无获准接入的表单。'
    if (selected.value && !legacy.value) void match()
  } catch (e: any) {
    if (current !== request) return
    const status = e.response?.status
    error.value = status === 403 ? '无权查看该接入目标。' : status === 409 ? '接入目标已失效，请核对发布状态。' : '接入目标加载失败，请重试。'
  } finally {
    if (current === request) loading.value = false
  }
}
watch([resourceId, objectId, inputKey], loadTarget, { immediate: true })

async function match(decision?: MasterMatchDecision, fresh = false) {
  const item = target.value
  if (!item || matching.value || (props.readonly && (fresh || decision || legacy.value))) return
  const current = ++request
  loading.value = false
  matching.value = true
  error.value = ''
  try {
    const matched = await pipelineTemplateApi.masterMatch({
      resource_id: resourceId.value, data_object_id: objectId.value, entity_id: item.entity_id, revision: item.revision,
      ...(!fresh && (legacy.value ? { legacy_map: fields.value } : { match_state: props.modelValue.match_state as MasterMatch['match_state'] })),
      ...(decision && { decision }),
    })
    if (current !== request) return
    if (!matched.rows.length || !matched.match_state) {
      error.value = matched.reason || '来源字段目录为空，无法匹配。'
      return
    }
    result.value = matched
    if (!props.readonly) emit('update:modelValue', {
      ...(fresh ? {} : props.modelValue), input_key: inputKey.value, form_key: item.form_key, entity_id: item.entity_id, revision: item.revision,
      field_map: matched.field_map, match_state: matched.match_state,
    })
  } catch (e: any) {
    if (current !== request) return
    const { status, data } = e.response || {}
    error.value = status === 403 ? '无权查看或配置来源字段，请核对权限。'
      : [400, 409, 422].includes(status) && typeof data?.detail === 'string' ? data.detail : '来源字段匹配失败，请重试。'
  } finally {
    if (current === request) {
      matching.value = false
      if (error.value) result.value = undefined
    }
  }
}
function toggle(field: MasterTarget['fields'][number], checked: boolean) {
  if (props.readonly || required(field)) return
  const field_map = { ...fields.value }
  if (checked) field_map[field.id] = field.source_field
  else delete field_map[field.id]
  emit('update:modelValue', { ...props.modelValue, field_map })
}
</script>

<template>
  <div class="master-sink">
    <div v-if="loading || matching" role="status">{{ problem }}…</div>
    <div v-if="error" role="alert">
      {{ error }}
      <PermissionButton v-if="resourceId && objectId" menu="ucp.pipelines" op="V" variant="link"
        @click="target ? match(undefined, !selected) : loadTarget()">重试</PermissionButton>
    </div>
    <template v-else-if="target && (!matching || result)">
      <div v-if="stale" role="alert">{{ problem }}</div>
      <el-form-item label="接入目标">
        <el-select :model-value="selected ? target.form_key : undefined" placeholder="选择接入目标" :disabled="readonly || matching" @update:model-value="match(undefined, true)">
          <el-option :value="target.form_key" label="创梦人力 → 人员 → 人员信息" />
        </el-select>
      </el-form-item>
      <template v-if="selected && key">
        <IngestionModeSelect :model-value="mode" label="同步方式" key-source="已发布的人员实体"
          :allowed-modes="target.modes" :key-labels="[`${key.name}（${key.code}）`]" :disabled="readonly || matching"
          @update:model-value="emit('update:modelValue', { ...modelValue, write_mode: $event })" />
        <MasterFieldMatches v-if="result" :result="result" :readonly="readonly" :op="op" :loading="matching" @decide="match" />
        <template v-else-if="legacy">
          <strong>获准字段 · {{ readonly ? '只读' : '勾选需要同步的字段' }}</strong>
          <UiCheckbox v-for="field in target.fields" :key="field.id" :model-value="fields?.[field.id] === field.source_field"
            :readonly="readonly || required(field)" @update:model-value="toggle(field, $event)">
            {{ field.name }}{{ required(field) ? '（必选）' : '' }}
            <span class="mapping-detail">{{ field.source_field }} → {{ field.code }} · {{ field.data_type }}</span>
          </UiCheckbox>
        </template>
        <PermissionButton v-if="!readonly" menu="ucp.pipelines" :op="op" :disabled="matching" @click="match()">重新匹配</PermissionButton>
      </template>
    </template>
  </div>
</template>

<style scoped>
.master-sink { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--spacing-2); }
.mapping-detail { display: block; color: var(--color-text-secondary); font-size: var(--font-size-xs); }
</style>
