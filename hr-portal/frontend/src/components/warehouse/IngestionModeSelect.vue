<script setup lang="ts">
import { computed, watch } from 'vue'
import { InfoFilled } from '@element-plus/icons-vue'

export type IngestionMode = 'current_snapshot' | 'incremental_upsert' | 'append' | 'period_full_snapshot'

const props = withDefaults(defineProps<{
  modelValue?: IngestionMode | null
  isPeriod?: boolean
  periodLabel?: string | null
  keyLabels?: string[]
  allowedModes?: IngestionMode[]
  label?: string
  keySource?: string
  disabled?: boolean
}>(), { modelValue: null, label: '入仓方式', keySource: '资产字段定义', isPeriod: false, periodLabel: null, keyLabels: () => [], disabled: false })
const emit = defineEmits<{ 'update:modelValue': [value: IngestionMode | null] }>()

const options = [
  { value: 'current_snapshot', label: '全量同步', description: '每次输入须代表约定范围内的完整当前状态。同一业务主键更新或新增，未出现的历史记录保留。' },
  { value: 'incremental_upsert', label: '增量变更', description: '每次仅输入新增或变更记录：同一业务主键更新或新增，不清理未出现的旧记录。' },
  { value: 'append', label: '流水追加', description: '每次只新增记录，不更新或删除已有历史数据。适用于日志、审批和事件流水。' },
  { value: 'period_full_snapshot', label: '期间覆盖', description: '仅更新一个完整期间，按全部业务主键更新或新增。快照不完整或缺少当期历史记录时停止写入，其他期间不变。' },
] as const
const isLockedPeriodMode = computed(() => props.isPeriod)
const selected = computed(() => options.find(option => option.value === props.modelValue))
const requiresBusinessKey = computed(() => props.modelValue != null ? props.modelValue !== 'append' : props.allowedModes && !props.allowedModes.includes('append'))
const visibleOptions = computed(() => options.filter(option =>
  (option.value === 'period_full_snapshot') === props.isPeriod && (!props.allowedModes || props.allowedModes.includes(option.value)),
))

watch(() => props.isPeriod, (isPeriod) => {
  if (isPeriod && !props.disabled && props.modelValue !== 'period_full_snapshot') emit('update:modelValue', 'period_full_snapshot')
}, { immediate: true })
</script>

<template>
  <el-form-item :label="label">
    <div class="ingestion-mode-row">
      <el-select :model-value="modelValue" :placeholder="`选择${label}`" :disabled="disabled || isLockedPeriodMode" style="width:100%" @update:model-value="emit('update:modelValue', $event)">
        <el-option v-for="option in visibleOptions" :key="option.value" :label="option.label" :value="option.value" :disabled="option.value !== 'append' && !keyLabels.length">
          <span>{{ option.label }}</span>
        </el-option>
      </el-select>
      <el-tooltip v-if="selected" :content="selected.description" placement="top" :show-after="200">
        <el-icon class="mode-info"><InfoFilled /></el-icon>
      </el-tooltip>
    </div>
    <div v-if="requiresBusinessKey" class="mode-meta">
      <div>业务主键：{{ keyLabels.length ? keyLabels.join(' + ') : '请先在字段管理中标记' }}</div>
      <div v-if="!keyLabels.length && isPeriod">首次配置请先保存来源并发现字段，再在字段管理中标记业务主键。</div>
      <div v-else-if="!keyLabels.length">首次配置请先选择“流水追加”完成字段发现，再在字段管理中标记业务主键。</div>
      <div v-else>业务主键来自{{ keySource }}。</div>
      <div v-if="isPeriod">期间字段：{{ periodLabel || '待配置' }}</div>
      <div v-if="isPeriod">期间字段与业务主键来自资产字段定义；月度资产固定使用期间覆盖。</div>
    </div>
  </el-form-item>
</template>

<style scoped>
.ingestion-mode-row { display:flex; align-items:center; gap:8px; width:100%; }
.mode-info { color:#909399; cursor:help; flex:none; font-size:16px; }
.mode-meta { margin-top:6px; color:#909399; font-size:12px; line-height:1.7; }
.option-note { float:right; color:#909399; font-size:12px; }
</style>
