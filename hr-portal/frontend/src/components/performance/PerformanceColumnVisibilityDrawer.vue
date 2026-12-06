<template>
  <UiDrawerShell v-model="open" title="自定义列" :close-disabled="saving" @close="cancel">
    <div class="column-drawer__side column-drawer__available">
      <h3>列表项</h3>
      <UiCheckbox v-for="column in columns" :key="column.key" class="column-option" :model-value="draftKeys.includes(column.key)" :disabled="column.locked || saving" @update:model-value="toggle(column.key)">
        {{ column.label }}
      </UiCheckbox>
    </div>
    <div class="column-drawer__side column-drawer__selected">
      <h3>已选：{{ draftKeys.length }}</h3>
      <div v-for="column in lockedColumns" :key="column.key" class="selected-column locked"><div class="selected-column__text"><PerformanceIconButton icon="LockOutlined" label="锁定列" static /><span>{{ column.label }}</span></div></div>
      <UiSortableList :items="draftColumns.filter(column => !column.locked)" item-key="key" :disabled="Boolean(saving)" @reorder="reorder">
        <template #default="{ item, index, dragging, itemStyle }">
          <div class="selected-column" :data-sortable-index="index" :style="itemStyle">
            <div class="selected-column__text"><UiDragHandle :label="`拖拽排序${item.label}`" :dragging="dragging" variant="compact" /><span>{{ item.label }}</span></div>
            <PerformanceRemoveButton :label="`移除${item.label}`" @click="toggle(item.key)" />
          </div>
        </template>
      </UiSortableList>
    </div>
    <template #footer><p v-if="errorMessage" class="column-drawer__error" role="alert">{{ errorMessage }}</p><PerformanceDrawerFooter :confirm-disabled="saving || confirmDisabled" :confirm-text="saving ? '保存中…' : '确定'" @confirm="confirm" @cancel="cancel" /></template>
  </UiDrawerShell>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import PerformanceDrawerFooter from './PerformanceDrawerFooter.vue'
import UiCheckbox from '../ui/UiCheckbox.vue'
import UiDrawerShell from '../ui/UiDrawerShell.vue'
import UiDragHandle from '../ui/UiDragHandle.vue'
import PerformanceIconButton from './PerformanceIconButton.vue'
import PerformanceRemoveButton from './PerformanceRemoveButton.vue'
import UiSortableList from '../ui/UiSortableList.vue'

export type PerformanceColumnOption = { key: string; label: string; locked?: boolean; width?: number | string; visible_by_default?: boolean; sortable?: boolean }
const props = defineProps<{ modelValue: boolean; columns: PerformanceColumnOption[]; selectedKeys: string[]; saving?: boolean; confirmDisabled?: boolean; errorMessage?: string; closeOnConfirm?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: boolean]; confirm: [keys: string[]] }>()
const draftKeys = ref<string[]>([])
const open = computed({ get: () => props.modelValue, set: value => { if (!props.saving) emit('update:modelValue', value) } })
const columnByKey = (key: string) => props.columns.find(column => column.key === key)
const lockedColumns = computed(() => props.columns.filter((column, index, columns) => column.locked && columns.findIndex(item => item.key === column.key) === index))
function normalize(keys: string[]) { return [...new Set([...lockedColumns.value.map(column => column.key), ...keys.filter(key => columnByKey(key) && !columnByKey(key)?.locked)])] }
watch(() => props.modelValue, value => { if (value) draftKeys.value = normalize(props.selectedKeys) }, { immediate: true })
watch(() => props.columns, () => { if (props.modelValue) draftKeys.value = normalize(draftKeys.value) }, { deep: true })
const draftColumns = computed(() => draftKeys.value.map(key => columnByKey(key)).filter((column): column is PerformanceColumnOption => Boolean(column)))
function toggle(key: string) { const column = columnByKey(key); if (props.saving || !column || column.locked) return; draftKeys.value = draftKeys.value.includes(key) ? draftKeys.value.filter(item => item !== key) : [...draftKeys.value, key] }
function reorder(from: number, to: number) { if (props.saving) return; const movable = draftKeys.value.filter(key => !columnByKey(key)?.locked); if (from < 0 || to < 0 || from >= movable.length || to >= movable.length) return; const [moved] = movable.splice(from, 1); movable.splice(to, 0, moved); draftKeys.value = normalize(movable) }
function cancel() { if (!props.saving) emit('update:modelValue', false) }
function confirm() { if (props.saving || props.confirmDisabled) return; emit('confirm', normalize(draftKeys.value)); if (props.closeOnConfirm !== false) emit('update:modelValue', false) }
</script>

<style scoped>
.column-drawer__error{margin:0;padding:var(--spacing-3) var(--spacing-5);color:var(--color-danger);font-size:var(--font-size-md)}
.column-drawer__side { flex: 0 0 50%; min-width: 0; padding: var(--spacing-4) var(--spacing-6); overflow: auto; }
.column-drawer__available { border-right: var(--ui-control-border-width) solid var(--performance-content-option-card-border); }
.column-drawer__side h3 { margin: 0 0 var(--spacing-2); color: var(--color-text-tertiary); font-size: var(--font-size-md); font-weight: var(--font-weight-semibold); line-height: var(--input-line-height); }
.column-option { display: grid; min-height: calc(var(--input-line-height) + 2 * var(--spacing-2)); padding-block: var(--spacing-2); }
.selected-column { display: flex; align-items: center; justify-content: space-between; min-height: calc(var(--input-line-height) + 2 * var(--spacing-2)); color: var(--color-text-primary); cursor: grab; }
.selected-column__text { display: flex; align-items: center; min-width: 0; overflow: hidden; }
.selected-column__text span:last-child { margin-left: var(--spacing-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.selected-column__text :deep(.performance-icon-button) { flex: 0 0 var(--ui-checkbox-size); width: var(--ui-checkbox-size); height: var(--ui-choice-target-size); padding: 0; color: var(--color-text-tertiary); }
.selected-column__text :deep(.performance-drag-handle) { margin-right: 0; }
.selected-column.locked { cursor: default; }
</style>
