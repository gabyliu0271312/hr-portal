<template>
  <UiDrawerShell :model-value="open" title="选择参考内容" width="var(--drawer-wide-width)" variant="captured" body-class="performance-drawer__body--flush" :keyboard="false" @close="close('cancel')">
        <div class="reference-drawer__content">
          <div class="reference-drawer__scroll">
            <section class="reference-drawer__group">
              <h3 class="reference-drawer__group-title">评估环节内容</h3>
              <div class="reference-drawer__list">
                  <PerformanceContentOptionCard v-for="option in nodeCandidates" :key="option.value" class="reference-option-card reference-option-card--node">
                    <template #leading>
                      <UiCheckbox class="reference-option-card__choice" :value="option.value" :model-value="selectedValues.includes(option.value)" compact @update:model-value="toggle(option.value)">
                        <span class="reference-option-card__text">{{ option.label }}</span>
                      </UiCheckbox>
                    </template>
                  </PerformanceContentOptionCard>
              </div>
            </section>
            <section class="reference-drawer__group">
              <h3 class="reference-drawer__group-title">更多参考内容</h3>
              <div class="reference-drawer__list">
                <UiCheckbox v-for="option in moreOptions" :key="option.value" class="reference-option-card reference-option-card--multiline" :value="option.value" :model-value="selectedValues.includes(option.value)" :aria-label="option.label" compact @update:model-value="toggle(option.value)">
                  <span class="reference-option-card__body">
                    <span class="reference-option-card__text">{{ option.label }}</span>
                    <span class="reference-option-card__description" v-if="option.description">{{ option.description }}</span>
                  </span>
                </UiCheckbox>
              </div>
            </section>
          </div>
          <footer class="reference-drawer__footer">
            <button class="reference-drawer__confirm" type="button" @click="$emit('confirm', [...selectedValues])">确认</button>
            <button class="reference-drawer__cancel" type="button" @click="close('cancel')">取消</button>
          </footer>
        </div>
  </UiDrawerShell>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import PerformanceContentOptionCard from './PerformanceContentOptionCard.vue'
import UiCheckbox from '../ui/UiCheckbox.vue'
import UiDrawerShell from '../ui/UiDrawerShell.vue'

export interface ReferenceOption {
  value: string
  label: string
  description?: string
}

const props = defineProps<{
  open: boolean
  nodeCandidates: ReferenceOption[]
  moreOptions: ReferenceOption[]
  selected?: string[]
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  confirm: [selected: string[]]
  cancel: []
}>()

const selectedValues = ref<string[]>([...(props.selected || [])])

watch(() => props.open, (open) => { if (open) selectedValues.value = [...(props.selected || [])] })

function toggle(value: string) {
  selectedValues.value = selectedValues.value.includes(value)
    ? selectedValues.value.filter((item) => item !== value)
    : [...selectedValues.value, value]
}

function close(reason: 'cancel') {
  if (reason === 'cancel') emit('cancel')
  emit('update:open', false)
}
</script>

<style scoped>
.reference-drawer__content { position: relative; display: flex; flex-direction: column; flex: 1; min-height: 0; }
.reference-drawer__scroll { flex: 1; overflow: auto; padding: var(--spacing-6); box-sizing: border-box; }
.reference-drawer__footer { position: relative; flex-shrink: 0; height: 62px; padding: 10px 0 20px 24px; z-index: 2; box-sizing: border-box; background: var(--color-bg-card); }
.reference-drawer__group + .reference-drawer__group { margin-top: 20px; }
.reference-drawer__group-title { margin: 0 0 12px; font-size: 14px; font-weight: 600; line-height: 22px; color: var(--color-text-primary); }
.reference-drawer__list { display: flex; flex-direction: column; gap: var(--performance-content-option-card-list-gap); }

.reference-option-card--node { display: flex; padding: 0; }
.reference-option-card--node :deep(.performance-content-option-card__content) { display: none; }
.reference-option-card__choice { flex: 1; align-self: stretch; align-items: center; padding-inline: var(--performance-content-option-card-padding-inline); }
.reference-option-card--multiline { min-height: 0; padding: var(--spacing-3) var(--spacing-4); border: var(--ui-control-border-width) solid var(--performance-content-option-card-border); border-radius: var(--performance-content-option-card-radius); }
.reference-option-card:hover, .reference-option-card:focus-within { border-color: var(--color-primary); }
.reference-option-card__choice, .reference-option-card--multiline { gap: var(--performance-content-option-card-gap); }
.reference-option-card__text { display: block; }
.reference-option-card__body { display: flex; flex-direction: column; min-width: 0; }
.reference-option-card__description { display: block; margin-top: var(--spacing-1); color: var(--color-text-tertiary); }

.reference-drawer__confirm { display: inline-flex; justify-content: center; align-items: center; min-width: 80px; height: 32px; margin-right: 12px; padding: 4px 11px; box-sizing: border-box; border: 1px solid var(--color-primary); border-radius: 6px; background: var(--color-primary); color: var(--color-bg-card); font-size: 14px; font-weight: 400; line-height: 22px; white-space: nowrap; cursor: pointer; transition: color 0.1s ease-in, background-color 0.1s ease-in, border-color 0.1s ease-in; }
.reference-drawer__confirm:active { background: var(--performance-confirm-submit-active); border-color: var(--performance-confirm-submit-active); }
.reference-drawer__cancel { display: inline-flex; justify-content: center; align-items: center; min-width: 80px; height: 32px; padding: 4px 11px; box-sizing: border-box; border: var(--ui-control-border-width) solid var(--performance-control-border); border-radius: 6px; background: var(--color-bg-card); color: var(--color-text-primary); font-size: 14px; font-weight: 400; line-height: 22px; white-space: nowrap; cursor: pointer; transition: color 0.1s ease-in, background-color 0.1s ease-in, border-color 0.1s ease-in; }
.reference-drawer__cancel:hover { background: var(--perf-n-200); }
</style>
