<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { performanceCycleApi, type AggregateDimensionLanguage, type AggregateDimensionOptions, type AggregateDimensionSettings } from '@/api/performance'
import UiButton from '@/components/ui/UiButton.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import AddOutlinedIcon from '../AddOutlinedIcon.vue'
import PerformanceDialogShell from '../PerformanceDialogShell.vue'
import PerformanceIconButton from '../PerformanceIconButton.vue'
import PerformanceLineTabs from '../PerformanceLineTabs.vue'
import PerformanceTextButton from '../PerformanceTextButton.vue'
import AggregateDimensionCard from './AggregateDimensionCard.vue'
import { dimensionLabels, errorMessage, hasRequiredFieldErrors, initialTenureCard, languageLabels, newCard } from './aggregateDimensions'

const props = defineProps<{ cycleId: number; setting: AggregateDimensionSettings; options: AggregateDimensionOptions }>()
const emit = defineEmits<{ close: []; reload: []; saved: [value: AggregateDimensionSettings] }>()
const draft = ref<AggregateDimensionSettings>(JSON.parse(JSON.stringify(props.setting)))
const language = ref<AggregateDimensionLanguage>('zh-CN')
const tabs = computed(() => draft.value.languages.map(key => ({ key, label: languageLabels[key] })))
const saving = ref(false)
const submitted = ref(false)
const conflict = ref(false)
const error = ref('')
const form = ref<HTMLFormElement | null>(null)

function toggle(enabled: boolean) {
  draft.value.enabled = enabled
  if (enabled && !draft.value.cards.length) {
    draft.value.cards = [draft.value.kind === 'hire_date' ? initialTenureCard() : newCard(draft.value.kind)]
  }
  error.value = ''
}

function selectLanguage(value: string) {
  if (value === 'zh-CN' || value === 'en-US') language.value = value
}

function addLanguage() {
  if (!draft.value.languages.includes('en-US')) draft.value.languages.push('en-US')
  selectLanguage('en-US')
}

async function confirm() {
  if (saving.value || conflict.value) return
  submitted.value = true
  error.value = ''
  if (hasRequiredFieldErrors(draft.value)) {
    selectLanguage('zh-CN')
    await nextTick()
    form.value?.querySelector('.performance-form-item--invalid')?.scrollIntoView?.({ block: 'nearest' })
    return
  }
  saving.value = true
  try {
    const value = await performanceCycleApi.saveAggregateDimension(props.cycleId, draft.value)
    emit('saved', value)
  } catch (cause) {
    conflict.value = (cause as { response?: { status?: number } })?.response?.status === 409
    error.value = errorMessage(cause, '保存失败，请重试')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <PerformanceDialogShell
    :model-value="true"
    :title="`编辑-${dimensionLabels[draft.kind]}`"
    width="var(--performance-dialog-md-width)"
    dialog-class="aggregate-dimension-editor"
    :loading="saving"
    @close="emit('close')"
  >
    <form ref="form" novalidate @submit.prevent="confirm">
      <div class="aggregate-enable">
        <span>启用聚合维度</span>
        <UiSwitch :model-value="draft.enabled" size="medium" aria-label="启用聚合维度" :disabled="saving" @update:model-value="toggle" />
      </div>
      <template v-if="draft.enabled">
        <div class="aggregate-language-bar">
          <PerformanceLineTabs class="aggregate-language-tabs" :tabs="tabs" :model-value="language" label="聚合维度语言" flush embedded @update:model-value="selectLanguage" />
          <PerformanceTextButton class="aggregate-add-language" label="添加多语言" :disabled="saving || draft.languages.length >= 2" @click="addLanguage">
            <template #icon><AddOutlinedIcon /></template>
          </PerformanceTextButton>
        </div>
        <div class="aggregate-cards">
          <div v-for="(card, index) in draft.cards" :key="card.id" class="aggregate-card-row">
            <AggregateDimensionCard v-model="draft.cards[index]" :index="index" :kind="draft.kind" :language="language" :options="options" :disabled="saving" :submitted="submitted" />
            <PerformanceIconButton
              v-if="draft.cards.length > 1" class="aggregate-card-delete" icon="DeleteTrashOutlined"
              :label="`删除聚合维度 ${index + 1}`" :disabled="saving" @click="draft.cards.splice(index, 1)"
            />
          </div>
          <PerformanceTextButton class="aggregate-add-card" label="添加聚合维度" :disabled="saving || draft.cards.length >= 30" @click="draft.cards.push(newCard(draft.kind))">
            <template #icon><AddOutlinedIcon /></template>
          </PerformanceTextButton>
        </div>
      </template>
    </form>
    <template #footer>
      <p v-if="error" role="alert" class="aggregate-editor-error">
        {{ error }} <UiButton v-if="conflict" variant="link" @click="emit('reload')">重新加载</UiButton>
      </p>
      <div class="aggregate-editor-actions">
        <UiButton :disabled="saving" @click="emit('close')">取消</UiButton>
        <UiButton variant="primary" :loading="saving" :disabled="conflict" @click="confirm">确定</UiButton>
      </div>
    </template>
  </PerformanceDialogShell>
</template>

<style scoped>
.aggregate-enable { display: flex; align-items: center; gap: var(--spacing-2); font-weight: var(--font-weight-medium); }
.aggregate-language-bar { display: flex; align-items: center; min-height: var(--performance-control-height); margin-top: var(--spacing-5); border-bottom: var(--ui-control-border-width) solid var(--color-line-divider); }
.aggregate-language-tabs :deep(.line-tabs-holder) { padding-block-start: 0; background: var(--color-bg-card); }
.aggregate-language-tabs :deep(.line-tabs-divider) { display: none; }
.aggregate-add-language { margin-inline-start: auto; }
.aggregate-cards { display: grid; gap: var(--spacing-4); margin-top: var(--spacing-4); }
.aggregate-card-row { display: flex; align-items: flex-start; gap: var(--spacing-1); min-width: 0; }
.aggregate-card-delete { flex: none; }
.aggregate-add-card { justify-self: start; }
.aggregate-editor-actions { display: flex; justify-content: flex-end; gap: var(--performance-dialog-footer-gap); }
.aggregate-editor-actions > * { min-width: var(--performance-dialog-button-width); }
.aggregate-editor-error { margin: 0 0 var(--spacing-2); color: var(--performance-field-error-color); }
</style>
