<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { EntityDefinition } from '@/api/masterData'
import { standardFieldsApi, type StandardFieldRelation, type StandardFieldSummary } from '@/api/standardFields'
import PerformanceAssessmentSelect from '@/components/performance/PerformanceAssessmentSelect.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'

const props = defineProps<{ modelValue?: StandardFieldRelation | null; ownerId?: number | null; entities?: EntityDefinition[]; readonly?: boolean; saving?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: StandardFieldRelation | null] }>()
const owner = computed(() => props.entities?.find(e => e.id === props.ownerId && e.is_active)?.entity_code)
const targets = computed(() => (props.entities || []).filter(e => e.is_active && (
  owner.value === 'person' && ['person', 'org_unit'].includes(e.entity_code) || owner.value === 'org_unit' && e.entity_code === 'person'
)))
const options = computed(() => targets.value.map(e => ({
  id: String(e.id), label: `${e.name}（${e.entity_code}）`,
  description: owner.value === 'org_unit' ? '仅用于组织 HRBP' : e.entity_code === 'org_unit' ? '所属组织' : '直属上级',
})))
const targetId = ref(props.modelValue?.target_entity_id)
const retry = ref(0)
const status = ref('')
const description = ref('')
watch([targetId, retry], async ([id], _, onCleanup) => {
  let stale = false
  onCleanup(() => { stale = true })
  const previous = props.modelValue
  if (!props.readonly) emit('update:modelValue', null)
  description.value = ''
  const target = targets.value.find(e => e.id === id)
  if (!target) {
    status.value = id ? '关联实体失效或无权访问。' : ''
    return
  }
  status.value = '正在核对目标字段…'
  const [key, label] = target.entity_code === 'org_unit' ? ['org_unit_code', 'org_unit_name'] : ['employee_no', 'full_name']
  try {
    const fields: StandardFieldSummary[] = []
    do {
      const page = await standardFieldsApi.list({ entity_id: id, is_active: true, offset: fields.length, limit: 100 })
      if (stale) return
      fields.push(...page.items)
      if (!page.items.length || fields.length >= page.total) break
    } while (true)
    const resolve = (code: string) => {
      const found = fields.filter(f => f.entity_id === id && f.is_active && f.data_type === 'string' && f.field_code === code)
      return found.length === 1 ? found[0] : null
    }
    const match = resolve(key), display = resolve(label)
    const stored = previous?.target_entity_id === id ? previous : null
    if (!match || !display || (stored && (stored.match_field_id !== match.id || stored.display_field_id !== display.id || stored.multiple && owner.value !== 'org_unit'))) {
      status.value = '匹配或展示字段缺失、冲突或已变更，请核对目标实体。'
      return
    }
    description.value = `${options.value.find(o => o.id === String(id))?.description}：按${match.field_name}（${key}）匹配，展示${display.field_name}（${label}）`
    status.value = ''
    if (!props.readonly) emit('update:modelValue', { target_entity_id: target.id, match_field_id: match.id, display_field_id: display.id, multiple: stored?.multiple ?? false })
  } catch {
    if (!stale) status.value = '无法加载目标字段，请重新选择关联实体。'
  }
}, { immediate: true })
</script>

<template>
  <div class="relation">
    <PerformanceAssessmentSelect label="关联实体" required :disabled="readonly || saving || !targets.length" :model-value="String(targetId || '')" :options="options" :placeholder="targets.length ? '选择关联实体' : '请先确认归属实体及可访问的目标'" @update:model-value="targetId === Number($event) ? retry++ : targetId = Number($event)" />
    <span v-if="status" role="status">{{ status }}</span>
    <template v-else-if="description && modelValue">
      <span>{{ description }}</span>
      <div v-if="owner === 'org_unit' && !readonly" class="relation__multiple">允许多选<UiSwitch aria-label="允许多选" :model-value="modelValue.multiple" :disabled="saving" @update:model-value="emit('update:modelValue', { ...modelValue, multiple: $event })" /></div>
      <span v-else>{{ modelValue.multiple ? '多选' : '单选' }}</span>
    </template>
  </div>
</template>

<style scoped>
.relation { display: grid; gap: var(--ui-form-label-gap); }
.relation > span { font-size: var(--font-size-sm); color: var(--color-text-secondary); }
.relation__multiple { display: flex; align-items: center; gap: var(--ui-form-label-gap); }
</style>
