<script setup lang="ts">
import { computed, nextTick, ref, useId, watch } from 'vue'
import UiButton from '../ui/UiButton.vue'
import AddOutlinedIcon from './AddOutlinedIcon.vue'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformanceFormItem from './PerformanceFormItem.vue'
import PerformanceIconButton from './PerformanceIconButton.vue'
import PerformancePopover from './PerformancePopover.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'
import PerformanceSearchSelect, { type PerformanceSearchSelectOption } from './PerformanceSearchSelect.vue'
import PerformanceTextButton from './PerformanceTextButton.vue'
import PerformanceTextField from './PerformanceTextField.vue'

export interface AssessmentVisibilityGroup {
  id: number
  name: string
  contentIds: string[]
}

const props = defineProps<{ open: boolean; groups: AssessmentVisibilityGroup[]; options: PerformanceSearchSelectOption[] }>()
const emit = defineEmits<{ 'update:open': [value: boolean]; confirm: [groups: AssessmentVisibilityGroup[]] }>()
const minimumGroupCount = 2
const formId = useId()
const nameId = (id: number) => `${formId}-group-${id}`
const draft = ref<AssessmentVisibilityGroup[]>([])
const submitted = ref(false)
const exampleOpen = ref(false)
const exampleAnchor = ref<HTMLElement | null>(null)
const scrollArea = ref<HTMLElement | null>(null)
const scrollContent = ref<HTMLElement | null>(null)
const overflowing = ref(false)
const canRemove = computed(() => draft.value.length > minimumGroupCount)
const optionIds = computed(() => new Set(props.options.map(option => option.value)))
let groupSequence = 0

function addGroup() {
  draft.value.push({ id: ++groupSequence, name: '', contentIds: [] })
}

function removeGroup(id: number) {
  if (canRemove.value) draft.value = draft.value.filter(group => group.id !== id)
}

function updateContents(group: AssessmentVisibilityGroup, value: string | string[] | null) {
  if (Array.isArray(value)) group.contentIds = [...group.contentIds.filter(id => !optionIds.value.has(id)), ...value]
}

async function confirm() {
  submitted.value = true
  const invalid = draft.value.find(group => !group.name.trim())
  if (invalid) {
    await nextTick()
    document.getElementById(nameId(invalid.id))?.focus()
    return
  }
  emit('confirm', draft.value.map(group => ({ ...group, name: group.name.trim(), contentIds: [...group.contentIds] })))
  emit('update:open', false)
}

watch(() => props.open, open => {
  exampleOpen.value = false
  if (!open) return
  submitted.value = false
  draft.value = props.groups.map(group => ({ ...group, contentIds: [...group.contentIds] }))
  groupSequence = Math.max(0, ...draft.value.map(group => group.id))
  while (draft.value.length < minimumGroupCount) addGroup()
}, { immediate: true })

watch([scrollArea, scrollContent], ([area, content], _, onCleanup) => {
  if (!area || !content) {
    overflowing.value = false
    return
  }
  const measure = () => { overflowing.value = area.scrollHeight > area.clientHeight }
  measure()
  if (typeof ResizeObserver === 'undefined') return
  const observer = new ResizeObserver(measure)
  observer.observe(area)
  observer.observe(content)
  onCleanup(() => observer.disconnect())
}, { flush: 'post' })
</script>

<template>
  <PerformanceDialogShell
    :model-value="open"
    title="设置分组"
    width="var(--performance-dialog-md-width)"
    dialog-class="assessment-group-dialog"
    @update:model-value="emit('update:open', $event)"
  >
    <form :id="formId" class="assessment-group-dialog__form" :class="{ 'assessment-group-dialog__form--overflow': overflowing }" novalidate @submit.prevent="confirm">
      <div ref="scrollArea" class="assessment-group-dialog__scroll">
        <div ref="scrollContent" class="assessment-group-dialog__content">
          <PerformancePromptNotice class="assessment-group-dialog__notice" type="info" multiline>
            <strong>说明:</strong>
            <ol>
              <li>在本页面，可根据人群将被评估人分组，并为不同的分组分别配置相应评估内容；</li>
              <li>
                在配置项目时，按照分组选定被评估人范围。
                <span ref="exampleAnchor">
                  <UiButton variant="link" :aria-expanded="exampleOpen" @click="exampleOpen = !exampleOpen" @keydown.esc.stop="exampleOpen = false">查看示例</UiButton>
                </span>
                <PerformancePopover :visible="exampleOpen" :anchor="exampleAnchor" close-on-outside @close="exampleOpen = false">
                  在模板中给各组选择评估内容，在项目中按对应分组选择被评估人。
                </PerformancePopover>
              </li>
              <li>每个人员分组可配置一个最重要的评估项，该评估项结果可代表被评估人的绩效结果在飞书人事等场景应用</li>
            </ol>
          </PerformancePromptNotice>

          <div class="assessment-group-dialog__groups">
            <div v-for="(group, index) in draft" :key="group.id" class="assessment-group-dialog__row">
              <div class="assessment-group-dialog__fields">
                <PerformanceFormItem
                  :label="`分组 ${index + 1}`"
                  :input-id="nameId(group.id)"
                  :invalid="submitted && !group.name.trim()"
                  :error-id="`${nameId(group.id)}-error`"
                  compact
                  required
                >
                  <PerformanceTextField
                    v-model="group.name"
                    :input-id="nameId(group.id)"
                    placeholder="请填写分组名称"
                    focus-style="border-only"
                    :invalid="submitted && !group.name.trim()"
                    :aria-describedby="submitted && !group.name.trim() ? `${nameId(group.id)}-error` : undefined"
                    required
                  />
                </PerformanceFormItem>
                <PerformanceFormItem label="评估内容" compact>
                  <PerformanceSearchSelect
                    class="ui-field-state--border-only"
                    :model-value="group.contentIds.filter(id => optionIds.has(id))"
                    :options="options"
                    :aria-label="`分组 ${index + 1} 评估内容`"
                    placeholder="请选择评估内容"
                    multiple
                    auto-height
                    @update:model-value="updateContents(group, $event)"
                  />
                </PerformanceFormItem>
              </div>
              <PerformanceIconButton v-if="canRemove" icon="DeleteTrashOutlined" :label="`删除分组 ${index + 1}`" @click="removeGroup(group.id)" />
            </div>
          </div>
        </div>
      </div>

      <div class="assessment-group-dialog__add">
        <PerformanceTextButton label="添加分组" @click="addGroup"><template #icon><AddOutlinedIcon /></template></PerformanceTextButton>
      </div>
    </form>
    <template #footer>
      <div class="assessment-group-dialog__actions">
        <UiButton variant="secondary" @click="emit('update:open', false)">取消</UiButton>
        <UiButton variant="primary" type="submit" :form="formId">确定</UiButton>
      </div>
    </template>
  </PerformanceDialogShell>
</template>

<style scoped>
:global(.assessment-group-dialog > .performance-dialog__body) { display: flex; min-height: 0; overflow: hidden; margin-bottom: 0; padding: 0; }
:global(.assessment-group-dialog > .performance-dialog__footer) { padding-top: var(--ui-dialog-content-gap); }
:global(.assessment-group-dialog:has(.assessment-group-dialog__form--overflow) > .performance-dialog__footer) { box-shadow: inset 0 var(--ui-control-border-width) var(--perf-n-300); }
.assessment-group-dialog__form { display: flex; flex: 1; flex-direction: column; min-width: 0; }
.assessment-group-dialog__scroll { min-height: 0; overflow: auto; }
.assessment-group-dialog__scroll::-webkit-scrollbar { width: var(--performance-table-scrollbar-size); }
.assessment-group-dialog__scroll::-webkit-scrollbar-thumb { border-radius: var(--radius-pill); background: var(--performance-table-scrollbar-thumb); }
.assessment-group-dialog__content { padding-inline: var(--ui-dialog-padding); }
.assessment-group-dialog__notice { margin-bottom: var(--spacing-4); }
.assessment-group-dialog__notice :deep(.prompt-notice__text) { margin-bottom: 0; }
.assessment-group-dialog__notice strong { font-weight: var(--font-weight-semibold); }
.assessment-group-dialog__notice ol { margin: var(--spacing-1) 0 0; padding-inline-start: var(--spacing-4); }
.assessment-group-dialog__groups { display: grid; gap: var(--spacing-2); }
.assessment-group-dialog__row { display: flex; align-items: flex-start; gap: var(--spacing-1); }
.assessment-group-dialog__fields {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, var(--performance-assessment-group-field-min-width)), 1fr));
  flex: 1;
  min-width: 0;
  gap: var(--spacing-4);
  padding: var(--spacing-4) var(--performance-assessment-group-card-padding-inline);
  border-radius: var(--radius-lg);
  background: var(--perf-n-100);
}
.assessment-group-dialog__fields :deep(.native-input::placeholder),
.assessment-group-dialog__fields :deep(.performance-select-shell__placeholder) { color: var(--color-text-placeholder); }
.assessment-group-dialog__fields :deep(.performance-select-shell__selector.is-open .performance-select-shell__arrow) { transform: rotate(.5turn); }
.assessment-group-dialog__add {
  display: flex;
  flex: none;
  padding: var(--performance-assessment-group-add-padding-top) var(--ui-dialog-padding) var(--spacing-5);
}
.assessment-group-dialog__actions { display: flex; justify-content: flex-end; gap: var(--spacing-3); }
</style>
