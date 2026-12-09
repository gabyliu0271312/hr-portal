<template>
  <div class="performance-content-renderer" :class="`performance-content-renderer--${variant}`">
    <PerformancePromptDisplay v-if="content.type === 'prompt' && content.prompt" :value="content.prompt" class="content-renderer-prompt" />
    <PerformanceContentSelectionFrame
      v-for="item in content.items"
      :key="item.id"
      variant="item"
      :class="[
        isRatingItem(item) ? 'content-renderer-rating' : 'content-renderer-item',
        'content-renderer-item--interactive',
        {
          'content-renderer-item--selected': selectionKey(item.id) === selectedItemId,
          'content-renderer-item--configured': hasItemSettings(item.id) || variant === 'configured-card',
          'content-renderer-item--custom-tag': isCustomTagItem(item),
          'content-renderer-item--hidden': isHiddenItem(item.id),
          'content-renderer-item--unavailable': isUnavailableItem(item.id),
          'content-renderer-item--readonly-surface': itemState(item.id).readonlySurface === true,
          'content-renderer-item--view': hasItemSettings(item.id) && itemState(item.id).mode === 'view',
          'content-renderer-item--name-hidden': isCustomTextItem(item) && itemState(item.id).hideName === true,
          'content-renderer-rating--name-hidden': isRatingItem(item) && itemState(item.id).hideName === true,
        },
      ]"
      :selected="selectionKey(item.id) === selectedItemId"
      :data-content-item-id="item.id"
      :aria-disabled="isHiddenItem(item.id) ? 'true' : undefined"
      @click.stop="interactive && $emit('select-item', item.id)"
    >
      <button v-if="isHiddenItem(item.id)" class="content-renderer-hidden-icon" type="button" aria-label="在此环节隐藏" tabindex="-1"><PerformanceVisibleLockIcon /></button>
      <PerformanceUnavailableOverlay v-if="isUnavailableItem(item.id)" />
      <template v-if="item.kind === 'prompt'">
        <PerformancePromptDisplay v-if="item.prompt" :value="item.prompt" class="content-renderer-prompt" />
      </template>
      <div v-else-if="itemState(item.id).mode === 'view' && !isRatingItem(item)">
        <PerformanceTemplateFieldRenderer class="content-renderer-view-preview" mode="readonly" :field="viewField(item)" :value="viewPreviewValue(item)" :label="item.label" :empty-answer-text="readonlyEmptyAnswerText" :hide-item-description="true" />
      </div>
      <PerformanceTemplateFieldRenderer v-else-if="isCustomSingleItem(item)" mode="edit" :editable="false" preview-only :field="singleField(item)" :value="singlePreviewValue(item)" :label="item.label" />
      <PerformanceTemplateFieldRenderer v-else-if="isCustomTagItem(item)" mode="edit" :editable="false" preview-only :assessment-tag-preview="variant === 'drawer-summary'" :field="tagField(item)" :value="tagPreviewValue(item)" :label="item.label" />
      <template v-else-if="isRatingItem(item)">
        <div v-if="itemState(item.id).mode === 'view'" class="content-renderer-rating__result" :style="{ '--rating-foreground': ratingResult(item).foreground }">
          <strong v-if="!itemState(item.id).hideName" class="performance-item-title content-renderer-rating__result-title">{{ item.label }}</strong>
          <PerformanceRatingTag class="content-renderer-rating__result-code" :label="ratingResult(item).code" :color="ratingResult(item).color" :foreground="ratingResult(item).foreground" />
          <span class="content-renderer-rating__result-name">{{ ratingResult(item).name }}</span>
        </div>
        <template v-else>
          <div class="content-renderer-rating__header">
            <strong v-if="!itemState(item.id).hideName" class="performance-item-title">{{ item.label }}</strong><i v-if="!itemState(item.id).hideName && (!hasItemSettings(item.id) || itemState(item.id).required)">*</i>
          </div>
          <p v-if="variant === 'drawer-summary' && item.hint" class="content-renderer-rating__description">{{ item.hint }}</p>
          <div class="content-renderer-rating__body">
            <PerformanceRatingControl class="content-renderer-rating__levels performance-content-renderer__rating" :options="ratingOptionsFor(item)" :allow-unknown="content.settings?.allowUnknown === true" :display-mode="item.ratingDisplayMode || content.ratingDisplayMode" :interactive="false" :preview-hover="variant !== 'drawer-summary'" />
          </div>
        </template>
      </template>
      <PerformanceAssessmentRichTextField v-else :label="item.label" :required="itemState(item.id).required && itemState(item.id).mode === 'fill'" :style="editorHeightStyle(item)">
        <PerformanceRichTextBox readonly>
          <div v-if="item.richText" class="content-renderer-editor__body" v-html="sanitizePerformanceRichTextHtml(item.richText)" />
          <div v-else class="content-renderer-editor__body content-renderer-editor__body--placeholder">{{ item.hint || emptyText }}</div>
        </PerformanceRichTextBox>
      </PerformanceAssessmentRichTextField>
    </PerformanceContentSelectionFrame>
  </div>
</template>
<script setup lang="ts">
import { toRefs } from 'vue'
import { mergeRatingOptions } from './performanceRatingOptions'
import { sanitizePerformanceRichTextHtml } from './performanceRichTextHtml'
import { performanceLevelForeground } from './performanceColorOptions'
import PerformanceRichTextBox from './PerformanceRichTextBox.vue'
import PerformanceAssessmentRichTextField from './PerformanceAssessmentRichTextField.vue'
import PerformanceContentSelectionFrame from './PerformanceContentSelectionFrame.vue'
import PerformanceVisibleLockIcon from './PerformanceVisibleLockIcon.vue'
import PerformanceUnavailableOverlay from './PerformanceUnavailableOverlay.vue'
import PerformanceRatingControl from './PerformanceRatingControl.vue'
import PerformanceRatingTag from './PerformanceRatingTag.vue'
import PerformanceTemplateFieldRenderer from './PerformanceTemplateFieldRenderer.vue'
import PerformancePromptDisplay from './PerformancePromptDisplay.vue'
import type { PerformancePromptValue as PromptValue, PerformanceTemplateField, PerformanceTemplateOption } from '@/api/performance'
type ContentItem = { id: string; label: string; hint?: string; richText?: string; settings?: { editorHeight?: number } & Record<string, unknown>; kind?: 'rating' | 'fill' | 'prompt'; prompt?: PromptValue; questionType?: 'text' | 'tag' | 'single'; options?: PerformanceTemplateOption[]; ratingDisplayMode?: '标签样式' | '下拉样式'; defaultAll?: boolean }
type Content = { type: 'work_summary' | 'rating' | 'custom' | 'reference' | 'prompt'; prompt?: PromptValue; settings?: { allowUnknown?: boolean; sampleOptionId?: string }; questionType?: 'text' | 'tag' | 'single'; defaultAll?: boolean; items: ContentItem[]; options?: PerformanceTemplateOption[]; ratingDisplayMode?: '标签样式' | '下拉样式' }
type ItemSettings = { mode: 'fill' | 'hidden' | 'view'; required: boolean; hideName?: boolean; hideDescription?: boolean; allowView?: boolean; readonlySurface?: boolean }

const props = withDefaults(defineProps<{
  content: Content
  variant?: 'configured-card' | 'editor-preview' | 'drawer-summary'
  emptyText?: string
  readonlyEmptyAnswerText?: string
  interactive?: boolean
  selectedItemId?: string | null
  selectionPrefix?: string
  itemSettings?: Record<string, ItemSettings>
}>(), { variant: 'configured-card', emptyText: '请输入内容', readonlyEmptyAnswerText: '', interactive: false, selectedItemId: null, selectionPrefix: '', itemSettings: () => ({}) })
const { content, variant, emptyText, interactive, selectedItemId } = toRefs(props)
defineEmits<{ 'select-item': [itemId: string] }>()
const selectionKey = (itemId: string) => props.selectionPrefix ? `${props.selectionPrefix}:${itemId}` : itemId
const isPromptItem = (item: ContentItem) => item.kind === 'prompt'
const isRatingItem = (item: ContentItem) => item.kind === 'rating' || (content.value.type === 'rating' && item.kind === undefined)
const isFillItem = (item: ContentItem) => !isPromptItem(item) && !isRatingItem(item)
const hasItemSettings = (itemId: string) => {
  const item = content.value.items.find(candidate => candidate.id === itemId)
  return Boolean(item && !isPromptItem(item) && Object.prototype.hasOwnProperty.call(props.itemSettings, itemId))
}
const itemState = (itemId: string): ItemSettings => props.itemSettings[itemId] || { mode: 'fill', required: false }
const isHiddenItem = (itemId: string) => hasItemSettings(itemId) && itemState(itemId).mode === 'hidden'
const isUnavailableItem = (itemId: string) => hasItemSettings(itemId) && itemState(itemId).allowView === false
const isCustomTextItem = (item: ContentItem) => isFillItem(item) && (content.value.type === 'custom' || content.value.type === 'rating' && item.kind === 'fill') && (item.questionType || content.value.questionType || 'text') === 'text'
const isCustomTagItem = (item: ContentItem) => isFillItem(item) && (content.value.type === 'custom' || content.value.type === 'rating' && item.kind === 'fill') && (item.questionType || content.value.questionType || 'text') === 'tag'
const isCustomSingleItem = (item: ContentItem) => isFillItem(item) && (content.value.type === 'custom' || content.value.type === 'rating' && item.kind === 'fill') && (item.questionType || content.value.questionType || 'text') === 'single'
const singleField = (item: ContentItem): PerformanceTemplateField => ({ id: item.id, type: 'single_select', label: item.label, description: item.hint, hide_name: itemState(item.id).hideName === true, hide_description: itemState(item.id).hideDescription === true, required: itemState(item.id).required && itemState(item.id).mode === 'fill', options: item.options ?? content.value.options ?? [] })
/* 预览无真实答案：单选组保持未选中（与 REA 模板预览一致） */
const singlePreviewValue = (_item?: ContentItem) => ''
/* REA 的富文本编辑器高度按字段持久化（工作总结 144 / 做得好的 188 / 待改进的 166），
   预览用 CSS 变量下发，未配置时回落到 144（预览默认值） */
const editorHeightStyle = (item: ContentItem) => item.settings?.editorHeight
  ? { '--content-editor-height': `${item.settings.editorHeight}px` }
  : {}
const tagField = (item: ContentItem): PerformanceTemplateField => ({ id: item.id, type: 'tag_with_followup', label: item.label, description: item.hint, hide_name: itemState(item.id).hideName === true, hide_description: itemState(item.id).hideDescription === true, required: itemState(item.id).required && itemState(item.id).mode === 'fill', options: item.options ?? content.value.options ?? [] })
const viewField = (item: ContentItem): PerformanceTemplateField => {
  if (isCustomTagItem(item)) return { ...tagField(item), required: false }
  if (isCustomSingleItem(item)) return { ...singleField(item), required: false }
  return { id: item.id, type: 'rich_text', label: item.label, required: false, hide_name: itemState(item.id).hideName === true }
}
const viewPreviewValue = (item: ContentItem) => {
  if (isCustomTagItem(item)) {
    const options = tagField(item).options || []
    return { tags: options.map(option => option.id), notes: Object.fromEntries(options.map(option => [option.id, ''])) }
  }
  return ''
}
const tagPreviewValue = (item: ContentItem) => ({ tags: (item.defaultAll ?? content.value.defaultAll) ? tagField(item).options!.map(option => option.id) : [], notes: {} })
const ratingOptionsFor = (item: ContentItem) => mergeRatingOptions(item.options, content.value.options || [])
// 查看绩效结果环节（mode === 'view'）的评分评级按最终结果展示：标题 + 等级代号 + 等级名称，
// 而不是像填写环节那样平铺所有可选等级代号。预览态无真实答案，取第一个等级作为示例值。
const ratingResult = (item: ContentItem) => {
  const options = ratingOptionsFor(item)
  /* 预览无真实答案：优先取内容上配置的示例档位（REA 该环节展示「3星 符合预期」） */
  const sampleOptionId = content.value.settings?.sampleOptionId
  const selected = (sampleOptionId && options.find(option => option.id === sampleOptionId || option.code === sampleOptionId)) || options[0]
  if (!selected) return { code: '—', name: '', color: undefined, foreground: '#1f2329' }
  const code = selected.code || selected.label
  const name = selected.code ? selected.label : selected.description || ''
  return { code, name, color: selected.color, foreground: selected.foreground || performanceLevelForeground(selected.color) }
}
</script>
<style scoped>
.performance-content-renderer{min-width:0;color:var(--color-text-primary)}
.performance-content-renderer--editor-preview{padding:0 var(--performance-content-editor-preview-inset-inline) var(--spacing-4)}
.content-renderer-prompt{margin:0}
.content-renderer-rating{position:relative;margin:var(--spacing-4) 0 0}
.content-renderer-rating__header{min-height:var(--performance-header-title-line-height);line-height:var(--performance-header-title-line-height)}
.content-renderer-rating__header>i{margin-left:var(--performance-content-label-gap);color:var(--performance-field-error-color);font-style:normal}
.content-renderer-rating__body{margin-top:var(--spacing-3)}
.content-renderer-rating__result{display:flex;align-items:center;min-width:0;min-height:var(--ui-tag-height)}
.content-renderer-rating__result-title{flex:0 0 auto;margin-right:var(--performance-rating-result-gap,var(--spacing-2))}
.content-renderer-rating__result-code{flex:0 0 auto;max-width:100%}
.content-renderer-rating__result-name{flex:0 0 auto;margin-left:var(--performance-rating-result-gap,var(--spacing-2));overflow:hidden;color:var(--rating-foreground,var(--color-text-primary));font-size:var(--font-size-md);line-height:var(--performance-input-line-height);white-space:nowrap;text-overflow:ellipsis}
.content-renderer-rating--name-hidden .content-renderer-rating__header{display:none}
.content-renderer-rating--name-hidden .content-renderer-rating__body{margin-top:0}
.content-renderer-item{position:relative}
.content-renderer-item--view :deep(.readonly-tag-panel){background:var(--performance-review-readonly-surface)}.content-renderer-view-preview{pointer-events:none}
.content-renderer-item--interactive{position:relative;padding:var(--spacing-2);border:var(--performance-content-item-border-width) solid transparent;border-radius:var(--radius-md);box-sizing:border-box;cursor:pointer}
.content-renderer-item--configured{width:100%;min-height:0;margin:0;padding:var(--performance-readonly-item-padding-block) var(--performance-readonly-item-padding-inline);border-radius:var(--radius-sm)}
.performance-content-renderer--configured-card .content-renderer-rating__header{min-height:var(--performance-item-title-line-height);line-height:var(--performance-item-title-line-height)}
.content-renderer-item--configured.content-renderer-rating--name-hidden{padding-block:var(--spacing-2)}
.content-renderer-rating--name-hidden .content-renderer-rating__levels{margin-top:0}
.content-renderer-item.is-selected{border-color:var(--performance-content-hover-border);box-shadow:none}
.content-renderer-item--configured :deep(.performance-assessment-rich-text-field){margin:0}
.content-renderer-item--configured :deep(.performance-assessment-rich-text-field__label){margin-bottom:var(--performance-content-label-gap)}
.content-renderer-hidden-icon{position:absolute;top:var(--spacing-1);right:var(--spacing-2);z-index:2;display:grid;place-items:center;width:var(--performance-icon-button-size);height:var(--performance-icon-button-size);padding:var(--spacing-1);border:0;background:transparent;color:var(--performance-content-unavailable-icon);pointer-events:none}
.content-renderer-hidden-icon svg{display:block;width:var(--performance-icon-size);height:var(--performance-icon-size);overflow:hidden}
.content-renderer-item--hidden :deep(.performance-template-field){opacity:var(--performance-content-hidden-opacity);pointer-events:none}
.content-renderer-item--hidden :deep(.performance-assessment-rich-text-field__label),.content-renderer-item--hidden :deep(.performance-rich-text-box),.content-renderer-item--hidden .content-renderer-editor__body{color:var(--performance-content-hidden-text)}
.content-renderer-item--name-hidden :deep(.performance-assessment-rich-text-field__label){display:none}
.content-renderer-item--hidden :deep(.performance-rich-text-box){border-color:var(--performance-content-hidden-border);background:var(--performance-content-hidden-background);pointer-events:none}
.content-renderer-item--hidden :deep(.performance-rich-toolbar){color:var(--color-border)}
.content-renderer-item--readonly-surface :deep(.performance-rich-text-box),.content-renderer-item--readonly-surface :deep(.tag-rich-text-input),.content-renderer-item--readonly-surface :deep(.tag-options){background:var(--performance-review-readonly-surface)}
.content-renderer-editor__body{min-height:var(--performance-content-editor-body-min-height);padding:var(--performance-input-label-gap) var(--spacing-25);color:var(--perf-n-600);font-size:var(--font-size-md);line-height:var(--performance-input-line-height);white-space:pre-wrap}

.performance-content-renderer--drawer-summary {
  display: grid;
  gap: var(--spacing-4);
}
.performance-content-renderer--drawer-summary > .content-renderer-item--interactive {
  margin: 0;
  padding: 0;
  border: 0;
  cursor: not-allowed;
}
.performance-content-renderer--drawer-summary > .content-renderer-item--interactive :deep(*) { cursor: inherit; }
.performance-content-renderer--drawer-summary > .content-renderer-item--interactive::before { content: none; }
.performance-content-renderer--drawer-summary :deep(.performance-assessment-rich-text-field) { margin: 0; }
.performance-content-renderer--drawer-summary :deep(.performance-assessment-rich-text-field__label) { margin-block-end: var(--spacing-2); }
.performance-content-renderer--drawer-summary :deep(.performance-rich-text-box) {
  box-sizing: border-box;
  min-height: var(--content-editor-height, var(--performance-assessment-drawer-rich-text-min-height));
}
.performance-content-renderer--drawer-summary .content-renderer-editor__body--placeholder { color: var(--color-text-placeholder); }
.performance-content-renderer--drawer-summary .content-renderer-rating__header {
  min-height: var(--performance-item-title-line-height);
  line-height: var(--performance-item-title-line-height);
}
.content-renderer-rating__description {
  margin: 0;
  color: var(--perf-n-600);
  line-height: var(--performance-item-title-line-height);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.performance-content-renderer--drawer-summary .content-renderer-rating__body { margin-block-start: var(--spacing-2); }
</style>
