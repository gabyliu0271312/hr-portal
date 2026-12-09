<template>
  <UiDrawerShell :model-value="open" :title="title" width="var(--drawer-wide-width)" variant="captured" class="assessment-content-drawer-panel" body-class="performance-drawer__body--flush" :mask="false" :keyboard="false" :close-disabled="!!activeType || groupSettingsOpen" @close="closeDrawer">
    <div ref="drawerRef" class="assessment-drawer" tabindex="-1" @keydown="onDrawerKeydown">
      <main class="drawer-body">
          <section v-if="!displayOnly" class="visibility-row">
            <div>
              <div class="visibility-title"><strong>评估内容分人群可见</strong><UiSwitch v-model="groupVisible" aria-label="评估内容分人群可见" /></div>
              <p>分组后，可根据不同人群评估要求，设置对应的评估内容</p>
            </div>
            <UiButton v-if="groupVisible" :disabled="!definitionEditable" @click="groupSettingsOpen = true">设置分组</UiButton>
          </section>
          <div class="divider" />

          <template v-if="drawerContents.length">
            <div class="drawer-actions">
              <CreateMenu ref="createMenuRef" :disabled="displayOnly || !definitionEditable" :allowed-types="props.allowedTypes" @select="openModal" />
              <UiButton class="expand-all-button" variant="text" :aria-expanded="allExpanded" @click="toggleAllExpanded">
                <template #icon>
                  <svg viewBox="0 0 24 24" aria-hidden="true" :data-icon="allExpanded ? 'MinimizeOutlined' : 'ExpandOutlined'">
                    <path v-if="allExpanded" fill="currentColor" d="M18.648 9.417h-2.6l4.48-4.48a1.019 1.019 0 0 0-.005-1.435.979.979 0 0 0-1.388 0l-4.487 4.486V5.417a1 1 0 1 0-2 0v5a.997.997 0 0 0 1 1h5a1 1 0 1 0 0-2ZM5.38 14.596h2.6l-4.48 4.48a1.019 1.019 0 0 0 .005 1.435.979.979 0 0 0 1.389 0l4.486-4.486v2.571a1 1 0 1 0 2 0v-5a.997.997 0 0 0-1-1h-5a1 1 0 1 0 0 2Z" />
                    <path v-else fill="currentColor" d="M6.4 19H9a1 1 0 1 1 0 2H4a.997.997 0 0 1-1-1v-5a1 1 0 1 1 2 0v2.571l4.486-4.486a.979.979 0 0 1 1.389 0c.393.396.4 1.04.005 1.435L6.4 19ZM18.985 6.5l-4.428 4.429a.993.993 0 0 1-1.405 0 1.006 1.006 0 0 1-.003-1.421L17.657 5h-2.672a1 1 0 1 1 0-2h5a.997.997 0 0 1 1 1v5a1 1 0 1 1-2 0V6.5Z" />
                  </svg>
                </template>
                {{ allExpanded ? '全部收起' : '全部展开' }}
              </UiButton>
            </div>
            <section class="created-list" aria-label="评估内容">
              <h3>评估内容</h3>
              <PerformanceContentOptionCard v-for="content in drawerContents" :key="content.id" variant="assessment" :expanded="expandedIds.has(content.id)" class="created-item" :class="{ 'created-item--unavailable': !canSelectContent(content) }">
                <template #leading>
                  <div class="created-item__leading">
                    <PerformanceInfoPopover v-if="!canSelectContent(content)" :content="selectionRestriction" variant="disabled-action" width="auto">
                      <PerformanceCheckbox :model-value="isContentSelected(content.id)" :label="content.name" disabled hide-label />
                    </PerformanceInfoPopover>
                    <PerformanceCheckbox v-else :model-value="isContentSelected(content.id)" :label="content.name" :disabled="displayOnly || isContentSelected(content.id)" hide-label @update:model-value="toggleAvailableContent(content)" />
                  </div>
                </template>
                <strong class="created-item__title">{{ content.name }}</strong>
                <template #description>
                  <p v-if="expandedIds.has(content.id) && content.description" class="created-item__description">{{ content.description }}</p>
                </template>
                <template #actions>
                  <div class="created-item__actions">
                    <PerformanceIconButton class="created-item__edit" icon="EditOutlined" :label="`编辑${content.name}`" :disabled="!definitionEditable" @click="editCreated(content)" />
                    <PerformanceIconButton v-if="libraryMode" class="created-item__delete" :class="{ 'is-delete-anchor': pendingDeletion?.id === content.id }" icon="DeleteTrashOutlined" :label="`删除${content.name}`" :disabled="displayOnly || !definitionEditable" @click="requestDeletion(content.id, $event)" />
                    <PerformanceExpandButton variant="neutral" :expanded="expandedIds.has(content.id)" :label="`${expandedIds.has(content.id) ? '收起' : '展开'}${content.name}`" @toggle="toggleExpanded(content.id)" />
                  </div>
                </template>
                <template #details>
                  <PerformanceContentRenderer class="created-item__details" :content="content" variant="drawer-summary" />
                </template>
              </PerformanceContentOptionCard>
            </section>
          </template>
          <section v-else class="empty-state" aria-label="评估内容列表">
            <el-empty :image-size="112" description="暂无内容" />
            <CreateMenu ref="createMenuRef" :disabled="displayOnly || !definitionEditable" :allowed-types="props.allowedTypes" @select="openModal" />
          </section>
        </main>
        <footer v-if="drawerContents.length" class="drawer-footer">
          <button class="button button--primary" type="button" @click="finishDrawer">确定</button>
          <button class="button button--secondary" type="button" @click="closeDrawer">取消</button>
        </footer>
    </div>
  </UiDrawerShell>
  <PerformanceAnchoredConfirm :anchor="pendingDeletion?.anchor ?? null" title="所有环节中该评估项将一并删除，确定删除吗？" @cancel="pendingDeletion = null" @confirm="confirmDeletion" />
  <PerformanceAssessmentGroupDialog
    v-if="groupSettingsOpen && groupVisible && !displayOnly && definitionEditable"
    v-model:open="groupSettingsOpen"
    :groups="assessmentGroups"
    :options="groupContentOptions"
    @confirm="assessmentGroups = $event"
  />
  <Teleport to="body">
    <PerformanceAssessmentEditorModal
      :open="!!activeType"
      :type="activeType || 'work_summary'"
      :label="activeLabel"
      :mode="editingCreatedId ? 'edit' : 'create'"
      :sorting="draggedIndex!==null"
      :chrome="false"
      @close="closeModal"
      @confirm="confirmContent"
      @keydown="onModalKeydown"
    >
        <header class="modal-header"><h2 :id="`${activeType}-title`">新建{{ activeLabel }}</h2><button ref="modalCloseRef" class="icon-button" type="button" :aria-label="`关闭新建${activeLabel}`" @click="closeModal"><Close /></button></header>
        <div class="modal-body">
          <div class="config-pane" :class="{ 'is-display-only': displayOnly }">
            <PerformanceFormField v-model="draft.name" label="名称" required placeholder="请输入名称" :invalid="submitted && !draft.name.trim()" />
            <PerformanceFormField v-model="draft.description" label="描述" textarea placeholder="请输入描述" />
            <h3 class="section-title">配置详情</h3>
            <template v-if="displayOnly">
              <div v-for="item in activeType === 'work_summary' ? workSummaryItems : items" :key="item.id" class="config-box item-card saved-item">
                <div class="config-box__heading"><span class="item-card__title">{{ item.kind === 'prompt' ? '提示项' : '填写项' }}</span><span class="item-card__actions"><PerformanceIconButton icon="DeleteTrashOutlined" :label="`删除${item.label || '提示项'}`" :disabled="item.kind !== 'prompt'" @click="removeCustomItem(item.id)" /></span></div>
                <PerformancePromptForm v-if="'prompt' in item && item.prompt" v-model="item.prompt" variant="inline" :invalid="submitted" />
                <template v-else>
                  <PerformanceAssessmentSelect v-if="item.kind === 'rating'" class="inside-select" label="评估项" :options="ratingOptions" :model-value="item.ratingOptionId || item.id" disabled />
                  <PerformanceFormField v-model="item.label" inside label="填写题名称" required :invalid="submitted && !item.label.trim()" />
                  <PerformanceFormField v-model="item.hint" inside label="提示" textarea />
                </template>
              </div>
              <PerformanceTemplateOperateBar v-if="activeType === 'custom' || activeType === 'rating'" :actions="[{ key: 'fill', label: '添加填写项', disabled: true }, { key: 'prompt', label: '添加提示' }]" @action="key => { if (key === 'prompt') addMixedItem('prompt') }" />
            </template>
            <template v-else-if="activeType === 'work_summary'">
              <PerformanceRepeatableFillItemList :horizontal-handle="horizontalHandle" :items="workSummaryItems" :invalid="submitted" @add="addWorkSummaryItem" @remove="removeWorkSummaryItem" @reorder="reorderWorkSummary" @drag-start="startSummarySort" @drag-end="finishSummarySort" @drag-cancel="cancelSummarySort" />
            </template>

            <template v-else-if="activeType === 'custom' || activeType === 'rating'">
              <PerformanceRepeatableFillItemList :horizontal-handle="horizontalHandle" v-model:items="items" :invalid="submitted" :mixed="true" :show-question-type="true" :tag-options="tagOptions" :rating-options="ratingOptions" @add="addMixedItem" @remove="removeCustomItem" @reorder="reorderCustomItems" @drag-start="startCustomSort" @drag-end="finishCustomSort" @drag-cancel="cancelCustomSort" />
            </template>
          </div>

          <div class="preview-pane">
            <span class="preview-label">预览</span>
            <PerformanceAssessmentPreviewHeader class="preview-root-header" heading-tag="h3" :name="draft.name.trim() || '未命名名称'" :description="draft.description" />
            <template v-if="activeType==='rating' || activeType==='custom'">
              <template v-for="item in items" :key="`preview-${item.id}`">
                <div v-if="item.kind === 'prompt' && item.prompt" class="prompt-preview"><PerformancePromptDisplay :value="item.prompt" /></div>
                <div v-else-if="item.kind === 'rating'" class="rating-preview"><strong>{{ item.label || '未命名评估项' }}</strong><PerformanceRatingControl :options="ratingItemOptions(item)" :display-mode="ratingItemDisplayMode(item)" :interactive="false" :preview-hover="true" :aria-label="`${item.label || '评估项'}预览`" /></div>
                <div v-else-if="item.questionType==='tag'" class="tag-preview"><PerformanceTemplateFieldRenderer mode="edit" :editable="true" :field="tagPreviewField(item)" :label="tagPreviewField(item).label" :value="tagPreviewValue(item)" @update:value="value => updateTagPreview(item, value)" /></div>
                <div v-else class="text-preview"><strong>{{ item.label.trim() || '未命名填写题' }}</strong><PerformanceRichTextEditor v-model="item.richText" :placeholder="item.hint || '请输入内容'" /></div>
              </template>
            </template>
            <template v-else-if="activeType==='work_summary'">
              <div v-for="item in workSummaryItems" :key="`preview-${item.id}`" class="text-preview"><strong>{{ item.label.trim() || '未命名填写题' }}</strong><PerformanceRichTextEditor :key="`editor-${item.id}`" v-model="item.richText" :placeholder="item.hint || '请输入内容'" /></div>
            </template>
            <div v-else-if="activeType!=='rating'" class="text-preview"><strong>{{ draft.itemName.trim() || '未命名填写题' }}</strong><PerformanceRichTextEditor v-model="draft.richText" :placeholder="draft.hint || '请输入内容'" /></div>
          </div>
        </div>
        <footer class="modal-footer"><button class="button button--secondary" type="button" @click="closeModal">取消</button><button class="button button--primary" type="button" @click="confirmContent">确定</button></footer>
    </PerformanceAssessmentEditorModal>
    <Transition name="toast"><div v-if="success" class="success-toast" role="status"><CircleCheckFilled /> 新建成功</div></Transition>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, defineComponent, h, nextTick, onBeforeUnmount, reactive, ref, watch, type Ref } from 'vue'
import PerformanceRichTextEditor from './PerformanceRichTextEditor.vue'
import PerformanceTemplateFieldRenderer from './PerformanceTemplateFieldRenderer.vue'
import PerformanceAssessmentPreviewHeader from './PerformanceAssessmentPreviewHeader.vue'
import type { PerformancePromptValue, PerformanceTemplateContentItem, PerformanceTemplateField } from '@/api/performance'
import { CircleCheckFilled, Close, Plus } from '@element-plus/icons-vue'
import { ElEmpty } from 'element-plus'
import UiDrawerShell from '../ui/UiDrawerShell.vue'
import PerformanceAssessmentEditorModal from './PerformanceAssessmentEditorModal.vue'
import PerformanceExpandButton from './PerformanceExpandButton.vue'
import PerformanceRepeatableFillItemList from './PerformanceRepeatableFillItemList.vue'
import PerformanceFormField from './PerformanceFormField.vue'
import PerformancePromptDisplay from './PerformancePromptDisplay.vue'
import PerformancePromptForm from './PerformancePromptForm.vue'
import PerformanceRatingControl from './PerformanceRatingControl.vue'
import { resolveRatingOptions } from './performanceRatingOptions'
import UiButton from '../ui/UiButton.vue'
import UiSwitch from '../ui/UiSwitch.vue'
import PerformanceAssessmentGroupDialog, { type AssessmentVisibilityGroup } from './PerformanceAssessmentGroupDialog.vue'
import PerformanceCheckbox from './PerformanceCheckbox.vue'
import PerformanceInfoPopover from './PerformanceInfoPopover.vue'
import PerformanceContentOptionCard from './PerformanceContentOptionCard.vue'
import PerformanceContentRenderer from './PerformanceContentRenderer.vue'
import PerformanceIconButton from './PerformanceIconButton.vue'
import PerformanceAnchoredConfirm from './PerformanceAnchoredConfirm.vue'
import PerformanceAssessmentSelect from './PerformanceAssessmentSelect.vue'
import PerformanceTemplateOperateBar from './PerformanceTemplateOperateBar.vue'

export type AssessmentContentType = 'work_summary' | 'rating' | 'custom'
export interface AssessmentOption { id:string; label:string; description?:string; disabled?:boolean; disabledReason?:string; levels?:string[]; levelOptions?:Array<{id:string;code?:string;label:string;name?:string;description?:string;color?:string}>; displayMode?:'标签样式'|'下拉样式' }
export interface AssessmentTagField { label:string; content:string }
export interface AssessmentTagOption extends AssessmentOption { defaultFields?:AssessmentTagField[] }
export interface AssessmentContentDraft { type:AssessmentContentType|'prompt'; name:string; description:string; items:Array<PerformanceTemplateContentItem>; prompt?:PerformancePromptValue; id?:string; content_id?:string; content_slot?:'fill'|'reference'|'adjustment'|'view'; settings?:{hideDescription?:boolean;allowMultiple?:boolean;allowUnknown?:boolean;mode?:string;required?:boolean}; ratingOptionId?:string; ratingDisplayMode?:'标签样式'|'下拉样式'; questionType?:'text'|'tag'; tagOptionId?:string; defaultAll?:boolean; options?:Array<{id:string;code?:string;label:string;name?:string;description?:string;placeholder?:string;color?:string}> }
interface WorkSummaryItem extends FillItem { richText:string }
interface FillItem { id:string; label:string; hint:string; richText?:string; kind?:'rating'|'fill'|'prompt'; prompt?:PerformancePromptValue; ratingOptionId?:string; ratingDisplayMode?:'标签样式'|'下拉样式'; questionType?:'text'|'tag'|'single'; tagOptionId?:string; defaultAll?:boolean; options?:Array<{id:string;code?:string;label:string;name?:string;description?:string;placeholder?:string;color?:string}> }

const props=withDefaults(defineProps<{open:boolean;libraryMode?:boolean;displayOnly?:boolean;definitionEditable?:boolean;horizontalHandle?:boolean;title?:string;ratingOptions?:AssessmentOption[];tagOptions?:AssessmentTagOption[];initialContents?:Array<AssessmentContentDraft&{id:string}>;availableContents?:Array<AssessmentContentDraft&{id:string}>;allowedTypes?:AssessmentContentType[];selectableContentIds?:string[];selectionRestriction?:string}>(),{title:'选择评估内容',definitionEditable:true,ratingOptions:()=>[],tagOptions:()=>[],initialContents:()=>[],availableContents:()=>[],allowedTypes:()=>['work_summary','rating','custom'],selectionRestriction:''})
const emit=defineEmits<{'update:open':[boolean];confirm:[AssessmentContentDraft[]];'delete-content':[string]}>()
const pendingDeletion = ref<{ id: string; anchor: HTMLElement } | null>(null)
const drawerRef=ref<HTMLElement|null>(null), modalRef=ref<HTMLElement|null>(null), modalCloseRef=ref<HTMLButtonElement|null>(null), createMenuRef=ref<{focus:()=>void}|null>(null)
const groupVisible=ref(true), activeType=ref<AssessmentContentType|null>(null), submitted=ref(false), itemSubmitted=ref(false), success=ref(false), draggedIndex=ref<number|null>(null), dragAnnouncement=ref(''), editingCreatedId=ref<string|null>(null), expandedIds=ref<Set<string>>(new Set())
const items=ref<FillItem[]>([]), created=ref<Array<AssessmentContentDraft&{id:string}>>([])
const tagSelections=ref<Record<string,string[]>>({})
const tagPreviewNotes=ref<Record<string,string>>({})
const previousDefaultAll=ref<Record<string,boolean>>({})
const previousTagOption=ref<Record<string,string>>({})
const drawerContents=computed(()=>{
  const byId=new Map<string, AssessmentContentDraft&{id:string}>()
  props.availableContents.forEach(content=>{
    const id=content.content_id||content.id
    if(id)byId.set(id,{ ...content,id,content_id:id })
  })
  created.value.forEach(content=>{
    const id=content.content_id||content.id
    if(id)byId.set(id,{ ...content,id,content_id:id })
  })
  return [...byId.values()]
})
const groupSettingsOpen = ref(false)
const assessmentGroups = ref<AssessmentVisibilityGroup[]>([])
const groupContentOptions = computed(() => drawerContents.value.filter(canSelectContent).map(content => ({ value: content.id, label: content.name })))
const workSummaryItems=ref<WorkSummaryItem[]>([])
const draft=reactive({name:'',description:'',itemName:'',hint:'',richText:'',ratingOptionId:'',questionType:'text' as 'text'|'tag',tagOptionId:'',defaultAll:false})
let idCounter=0,contentCounter=0,successTimer:ReturnType<typeof setTimeout>|null=null
const nextId=()=>{let id:string;do{id=`assessment-content-${++idCounter}`}while([...items.value,...workSummaryItems.value,...drawerContents.value.flatMap(content=>content.items)].some(item=>item.id===id));return id}
const nextContentId=()=>`content-${Date.now()}-${++contentCounter}`
const activeLabel=computed(()=>({work_summary:'工作总结',rating:'评分评级',custom:'自定义'} as const)[activeType.value!]||'')
function ratingItemOptions(item:FillItem){const option=props.ratingOptions.find(candidate=>candidate.id===item.ratingOptionId||candidate.id===item.id);return resolveRatingOptions(item.options,option?.levelOptions||(option?.levels||[]).map((label,index)=>({id:`${option?.id||item.id}-${index}`,label})))}
function ratingItemDisplayMode(item:FillItem){return item.ratingDisplayMode||props.ratingOptions.find(candidate=>candidate.id===item.ratingOptionId||candidate.id===item.id)?.displayMode||'标签样式'}
function normalizeTagItem(item:FillItem){
  const source=props.tagOptions.find(option=>option.id===item.tagOptionId)
  return {...item,label:item.label?.trim()?item.label:source?.label||'标签型填写题',hint:item.hint??source?.description??'',options:item.options!==undefined?item.options.map(option=>({...option,placeholder:option.placeholder??source?.defaultFields?.find(field=>field.label===option.label)?.content??''})):source?.defaultFields?.map((field,index)=>({id:`${item.tagOptionId}-${index}`,label:field.label,placeholder:field.content}))}
}
const tagSelectionFor=(item:FillItem)=>tagSelections.value[item.id] || []
const tagPreviewOptions=(item:FillItem)=>(normalizeTagItem(item).options||[]).map(option=>({...option,id:option.label}))
const tagPreviewField=(item:FillItem):PerformanceTemplateField=>{const normalized=normalizeTagItem(item);return{id:item.id,type:'tag_with_followup',label:normalized.label,description:normalized.hint,options:tagPreviewOptions(item),required:false}}
const tagPreviewValue=(item:FillItem)=>({tags:tagSelectionFor(item),notes:Object.fromEntries(tagPreviewOptions(item).map(option=>[option.id,tagPreviewNotes.value[`${item.id}:${option.id}`]||'']))})
function updateTagPreview(item:FillItem,value:unknown){
  const next=value as {tags:string[];notes?:Record<string,string>}
  tagSelections.value={...tagSelections.value,[item.id]:next.tags}
  Object.entries(next.notes||{}).forEach(([label,note])=>{tagPreviewNotes.value[`${item.id}:${label}`]=note})
}
function syncTagSelections(){
  const next={...tagSelections.value}
  items.value.forEach(item=>{
    if(item.questionType!=='tag')return
    const fields=normalizeTagItem(item).options || []
    const wasDefaultAll=previousDefaultAll.value[item.id] === true
    const previousOption=previousTagOption.value[item.id]
    const optionChanged=previousOption !== undefined && previousOption !== item.tagOptionId
    if(optionChanged)next[item.id]=item.defaultAll ? fields.map(field=>field.label) : []
    else if(!Object.prototype.hasOwnProperty.call(next,item.id))next[item.id]=item.defaultAll ? fields.map(field=>field.label) : []
    else if(item.defaultAll === true && !wasDefaultAll)next[item.id]=fields.map(field=>field.label)
    else next[item.id]=next[item.id].filter(label=>fields.some(field=>field.label===label))
    previousDefaultAll.value[item.id]=item.defaultAll === true
    previousTagOption.value[item.id]=item.tagOptionId || ''
  })
  tagSelections.value=next
}
const allExpanded = computed(() => drawerContents.value.length > 0 && drawerContents.value.every(content => expandedIds.value.has(content.id)))

watch(() => props.open, open => {
  if (open) {
    expandedIds.value = new Set()
    created.value = props.initialContents.map(content => {
      const id = content.content_id || content.id || nextId()
      return JSON.parse(JSON.stringify({ ...content, id, content_id: id }))
    })
    void nextTick(() => drawerRef.value?.focus())
  } else {
    activeType.value = null
    groupSettingsOpen.value = false
    pendingDeletion.value = null
  }
}, { immediate: true })
const canDeleteContent = computed(() => props.open && props.libraryMode && !props.displayOnly && props.definitionEditable)
watch(canDeleteContent, enabled => { if (!enabled) pendingDeletion.value = null })
function requestDeletion(id: string, event: MouseEvent) {
  if (canDeleteContent.value && event.currentTarget instanceof HTMLElement) pendingDeletion.value = { id, anchor: event.currentTarget }
}
function confirmDeletion() {
  const id = pendingDeletion.value?.id
  pendingDeletion.value = null
  if (!id || !canDeleteContent.value) return
  created.value = created.value.filter(content => contentKey(content) !== id)
  expandedIds.value.delete(id)
  assessmentGroups.value = assessmentGroups.value.map(group => ({ ...group, contentIds: group.contentIds.filter(contentId => contentId !== id) }))
  emit('delete-content', id)
  void nextTick(() => drawerRef.value?.focus())
}
watch(() => props.displayOnly || !props.definitionEditable, locked => { if (locked) groupSettingsOpen.value = false })
watch(()=>draft.questionType,()=>{ itemSubmitted.value=false })
watch([items,()=>props.tagOptions],syncTagSelections,{deep:true,immediate:true})
function resetDraft(){Object.assign(draft,{name:'',description:'',itemName:'',hint:'',richText:'',ratingOptionId:'',questionType:'text',tagOptionId:'',defaultAll:false});items.value=[];tagSelections.value={};tagPreviewNotes.value={};previousDefaultAll.value={};previousTagOption.value={};workSummaryItems.value=[];submitted.value=false;itemSubmitted.value=false;draggedIndex.value=null;dragAnnouncement.value=''}
function closeDrawer(){activeType.value=null;emit('update:open',false)}
function contentKey(content:AssessmentContentDraft&{id:string}){return content.content_id||content.id}
function isContentSelected(id:string){return created.value.some(content=>contentKey(content)===id)}
function canSelectContent(content:AssessmentContentDraft&{id:string}){return props.selectableContentIds === undefined || props.selectableContentIds.includes(contentKey(content))}
function toggleAvailableContent(content:AssessmentContentDraft&{id:string}){
  const id=contentKey(content)
  if(props.displayOnly || isContentSelected(id)||!canSelectContent(content))return
  created.value.push(JSON.parse(JSON.stringify({ ...content, id, content_id:id })))
}
function finishDrawer(){if(created.value.some(content=>!canSelectContent(content)))return;emit('confirm',created.value.map(content=>({ ...content, content_id:content.content_id||content.id })));emit('update:open',false)}
function openModal(type:AssessmentContentType, content?:AssessmentContentDraft&{id:string}){
  if(!props.definitionEditable || (props.displayOnly && !content))return
  resetDraft(); editingCreatedId.value=content?(content.content_id||content.id):null; activeType.value=type
  if(content){
    Object.assign(draft,{name:content.name,description:content.description,ratingOptionId:content.ratingOptionId||(type==='rating'?content.items[0]?.id||'':''),questionType:content.questionType||'text',tagOptionId:content.tagOptionId||'',defaultAll:!!content.defaultAll})
    if(type==='work_summary' || type==='custom' || type==='rating') {
      const fillItems=content.items.length?content.items:[{id:nextId(),label:'',hint:'',richText:''}]
      const targetItems=fillItems.map(item=>JSON.parse(JSON.stringify({...item,kind:item.kind||(type==='rating'?'rating':'fill'),ratingOptionId:item.kind==='rating'||(type==='rating'&&!item.kind)?(item as FillItem).ratingOptionId||content.ratingOptionId||item.id:undefined,ratingDisplayMode:item.ratingDisplayMode||(type==='rating'&&item.kind!=='fill'&&item.kind!=='prompt'?content.ratingDisplayMode:undefined),richText:item.richText||'',questionType:item.questionType||content.questionType||'text',tagOptionId:item.tagOptionId??content.tagOptionId,defaultAll:item.defaultAll??content.defaultAll,options:item.options??(item.kind==='fill'&&type==='rating'?undefined:(item.kind==='rating'&&item.ratingOptionId&&item.ratingOptionId!==content.ratingOptionId?undefined:content.options))})))
      if(type==='work_summary') workSummaryItems.value=targetItems
      else items.value=targetItems
    } else if(type==='rating') items.value=[]
  } else if(type==='rating') {
    items.value.push(createRatingItem())
  } else if(type==='work_summary') {
    workSummaryItems.value.push(createWorkSummaryItem())
  } else if(type==='custom') {
    items.value.push(createCustomFillItem())
  }
  void nextTick(()=>modalCloseRef.value?.focus())
}
function closeModal(){activeType.value=null;editingCreatedId.value=null;resetDraft();void nextTick(()=>drawerRef.value?.focus())}
function toggleExpanded(id:string){const next=new Set(expandedIds.value);next.has(id)?next.delete(id):next.add(id);expandedIds.value=next}
function toggleAllExpanded(){expandedIds.value=allExpanded.value?new Set():new Set(drawerContents.value.map(item=>item.id))}
function editCreated(content:AssessmentContentDraft&{id:string}){if(content.type==='prompt')return;openModal(content.type,content)}
defineExpose({ openEditor: (content: AssessmentContentDraft & { id: string }) => { if(content.type!=='prompt')openModal(content.type, content) } })
function addWorkSummaryItem(){if(props.displayOnly)return;workSummaryItems.value.push(createWorkSummaryItem())}
function createCustomFillItem():FillItem{return{id:nextId(),label:'',hint:'',richText:'',kind:'fill',questionType:'text',tagOptionId:'',defaultAll:false}}
function createPromptItem():FillItem{return{id:nextId(),label:'',hint:'',kind:'prompt',prompt:{title:'',content:'',color:'#3B82F6',scope:'all',showIcon:false}}}
function createRatingItem():FillItem{return{id:nextId(),label:'',hint:'',kind:'rating',ratingOptionId:''}}
function addMixedItem(kind:'fill'|'prompt'='fill'){if(props.displayOnly && kind!=='prompt')return;items.value.push(kind==='prompt'?createPromptItem():createCustomFillItem())}
function createWorkSummaryItem():WorkSummaryItem{return{id:nextId(),label:'',hint:'',richText:''}}
function removeCustomItem(indexOrId:number|string){const item=typeof indexOrId==='number'?items.value[indexOrId]:items.value.find(item=>item.id===indexOrId);if(props.displayOnly && item?.kind!=='prompt')return;items.value=items.value.filter(candidate=>candidate.id!==item?.id);itemSubmitted.value=false}
function removeWorkSummaryItem(index:number){if(props.displayOnly||activeType.value!=='work_summary'||workSummaryItems.value.length<2)return;workSummaryItems.value.splice(index,1)}
function reorderItems(target:Ref<FillItem[]>,from:number,to:number){
  if(props.displayOnly||from===to)return
  const next=target.value.slice()
  const [item]=next.splice(from,1)
  if(!item)return
  next.splice(to,0,item)
  target.value=next
}
function reorderWorkSummary(from:number,to:number){reorderItems(workSummaryItems,from,to)}
function reorderCustomItems(from:number,to:number){reorderItems(items,from,to)}
function startSummarySort(index:number){draggedIndex.value=index}
function finishSummarySort(){draggedIndex.value=null}
function cancelSummarySort(){draggedIndex.value=null}
function startCustomSort(index:number){draggedIndex.value=index}
function finishCustomSort(){draggedIndex.value=null}
function cancelCustomSort(){draggedIndex.value=null}
function validItem(){
  if(activeType.value==='work_summary')return workSummaryItems.value.length>0&&workSummaryItems.value.every(item=>!!item.label.trim())
  return items.value.length>0&&items.value.every(item=>item.kind==='prompt'?!!item.prompt?.content?.trim()&&item.prompt.content.length<=2000:item.kind==='rating'?!!item.ratingOptionId:item.questionType==='tag'?!!item.tagOptionId:!!item.label.trim())
}
function confirmContent(){
  submitted.value=true;if(!props.definitionEditable||!activeType.value||!draft.name.trim()||(!props.displayOnly && !validItem()))return
  if(props.displayOnly){
    const existing=drawerContents.value.find(content=>contentKey(content)===editingCreatedId.value)
    if(!existing)return
    const edited=activeType.value==='work_summary'?workSummaryItems.value:items.value
    if(edited.some(item=>item.kind==='prompt'?!item.prompt?.content.trim()||item.prompt.content.length>2000:!item.label.trim()))return
    const next={...existing,name:draft.name.trim(),description:draft.description.trim(),items:[...edited.flatMap(changed=>{
      const item=existing.items.find(item=>item.id===changed.id)
      if(item && item.kind!=='prompt')return[{...item,label:changed.label.trim(),hint:changed.hint.trim()}]
      if(changed.kind!=='prompt'||!changed.prompt)return[]
      return[{...item,id:changed.id,kind:'prompt' as const,label:'',hint:'',prompt:JSON.parse(JSON.stringify(changed.prompt))}]
    }),...existing.items.filter(item=>item.kind!=='prompt'&&!edited.some(changed=>changed.id===item.id))]}
    const index=created.value.findIndex(content=>contentKey(content)===contentKey(existing))
    if(index>=0)created.value[index]=next;else created.value.push(next)
    emit('confirm',created.value)
    closeModal()
    return
  }
  const finalItems:AssessmentContentDraft['items']=activeType.value==='work_summary'
    ? workSummaryItems.value.map(({id,label,hint,richText})=>({id,label:label.trim(),hint:hint.trim(),richText,kind:'fill' as const}))
    : items.value.map(item=>{const normalized=item.questionType==='tag'?normalizeTagItem(item):item;return{...normalized,label:normalized.label.trim(),hint:(normalized.hint??'').trim()}})
  const existing=editingCreatedId.value?drawerContents.value.find(item=>contentKey(item)===editingCreatedId.value):undefined
  const preservedItems=finalItems.map(item=>({...existing?.items.find(value=>value.id===item.id),...item,options:item.kind==='rating'?ratingItemOptions(item):item.options}))
  const ratingItem=preservedItems.find(item=>item.kind==='rating')
  const ratingOptionId=ratingItem?.ratingOptionId
  const ratingLevels=ratingItem?ratingItemOptions(ratingItem):[]
  const option=props.ratingOptions.find(candidate=>candidate.id===ratingOptionId)
  const sameRating=existing?.ratingOptionId===ratingOptionId
  const nextContent={...existing,type:activeType.value,name:draft.name.trim(),description:draft.description.trim(),items:preservedItems,ratingOptionId,ratingDisplayMode:activeType.value==='rating'?(sameRating?existing?.ratingDisplayMode||option?.displayMode:option?.displayMode):undefined,questionType:undefined,tagOptionId:undefined,defaultAll:undefined,options:activeType.value==='rating'?(sameRating?existing?.options??ratingLevels:ratingLevels):existing?.options}
  if(editingCreatedId.value){const id=editingCreatedId.value;const saved={...nextContent,id,content_id:existing?.content_id||id};const index=created.value.findIndex(item=>contentKey(item)===id);if(index>=0)created.value[index]=saved;else created.value.push(saved)}
  else {const contentId=nextContentId();created.value.push({id:contentId,content_id:contentId,...nextContent})}
  activeType.value=null;editingCreatedId.value=null;resetDraft();success.value=true;if(successTimer)clearTimeout(successTimer);successTimer=setTimeout(()=>success.value=false,2200);void nextTick(()=>drawerRef.value?.focus())
}
function focusables(root:HTMLElement|null){return root?Array.from(root.querySelectorAll<HTMLElement>('button:not([disabled]),input:not([disabled]),textarea:not([disabled]),[contenteditable="true"],[tabindex]:not([tabindex="-1"])')).filter(e=>e.offsetParent!==null||import.meta.env.MODE==='test'):[]}
function trapTab(event:KeyboardEvent,root:HTMLElement|null){const list=focusables(root);if(!list.length)return;const first=list[0],last=list[list.length-1];if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus()}else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus()}}
function onDrawerKeydown(event:KeyboardEvent){if(activeType.value || groupSettingsOpen.value || pendingDeletion.value)return;if(event.key==='Escape'){event.preventDefault();closeDrawer()}else if(event.key==='Tab')trapTab(event,drawerRef.value)}
function onModalKeydown(event:KeyboardEvent){if(event.key==='Escape'){event.preventDefault();closeModal()}else if(event.key==='Tab'){const active=document.activeElement;const root=event.currentTarget as HTMLElement|null;if(!event.shiftKey&&active?.classList.contains('button--primary')){event.preventDefault();(root?.querySelector<HTMLButtonElement>('.performance-editor-modal__close')||modalCloseRef.value)?.focus();return}trapTab(event,root)}}
onBeforeUnmount(()=>{if(successTimer)clearTimeout(successTimer)})

const CreateMenu=defineComponent({props:{disabled:Boolean,allowedTypes:{type:Array as ()=>AssessmentContentType[],default:()=>['work_summary','rating','custom']}},emits:['select'],setup(p,{emit:e,expose}){const open=ref(false),button=ref<HTMLButtonElement|null>(null);expose({focus:()=>button.value?.focus()});return()=>h('div',{class:'create-anchor'},[h('button',{ref:button,class:'button button--secondary create-button',type:'button',disabled:p.disabled,'aria-expanded':String(open.value),'aria-haspopup':'menu',onClick:()=>{if(!p.disabled)open.value=!open.value}},[h(Plus),h('span','新建')]),open.value&&!p.disabled?h('div',{class:'create-menu',role:'menu'},p.allowedTypes.map(type=>h('button',{type:'button',role:'menuitem',onClick:()=>{open.value=false;e('select',type)}},type==='work_summary'?'工作总结':type==='rating'?'评分评级':'自定义'))):null])}})
</script>

<style scoped>
:global(.performance-drawer__panel.assessment-content-drawer-panel) {
  right: calc(100% - 100vw);
}

.modal-slot { display: contents; }
.modal-slot > .modal-header, .modal-slot > .modal-footer { display: none; }
.assessment-drawer{position:relative;display:flex;flex:1;min-width:0;min-height:0;flex-direction:column;background:var(--color-bg-card);outline:0;color:var(--color-text-primary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}
.drawer-header,.modal-header{display:flex;align-items:center;justify-content:space-between;height:var(--performance-assessment-drawer-header-height);min-height:var(--performance-assessment-drawer-header-height);padding:0 var(--spacing-5);border-bottom:var(--ui-control-border-width) solid var(--perf-n-300);box-sizing:border-box}
.drawer-header h2,.modal-header h2{margin:0;font-size:var(--page-title-size);font-weight:600;line-height:var(--page-title-line-height)}
.icon-button{display:grid;place-items:center;width:var(--control-height);height:var(--control-height);padding:calc((var(--control-height) - var(--performance-assessment-close-icon-size)) / 2);border:0;border-radius:var(--radius-md);background:transparent;color:var(--performance-icon-button-color);cursor:pointer}
.icon-button:hover,.icon-button:focus-visible{background:var(--perf-n-200);outline:0}
.icon-button svg{width:var(--performance-assessment-close-icon-size)}
.drawer-body{position:relative;flex:1;min-height:0;overflow:auto;padding:var(--spacing-5);box-sizing:border-box}
.visibility-row{display:flex;justify-content:space-between}
.visibility-title{display:flex;align-items:center;gap:var(--spacing-2)}
.visibility-row p{margin:0;color:var(--perf-n-600)}
.toggle{position:relative;width:var(--performance-switch-width);height:var(--performance-switch-height);padding:0;border:0;border-radius:var(--radius-lg);background:var(--color-border);cursor:pointer}
.toggle span{position:absolute;top:calc(var(--spacing-1) / 2);left:calc(var(--spacing-1) / 2);width:var(--performance-switch-handler-size);height:var(--performance-switch-handler-size);border-radius:50%;background:var(--color-bg-card)}
.toggle--on{background:var(--color-primary)}
.toggle--on span{left:calc(var(--performance-switch-width) - var(--performance-switch-handler-size) - var(--spacing-1) / 2)}
.divider{height:var(--ui-control-border-width);margin-top:var(--spacing-5);background:var(--perf-n-300)}
.button{display:inline-flex;align-items:center;justify-content:center;height:var(--control-height);padding:var(--spacing-1) var(--spacing-4);border-radius:var(--radius-md);box-sizing:border-box;font:inherit;cursor:pointer}
.button--secondary{border:var(--ui-control-border-width) solid var(--performance-button-secondary-border);background:var(--performance-button-secondary-background);color:var(--performance-button-secondary-text)}
.button--secondary:hover,.button--secondary:focus-visible{border-color:var(--color-primary);color:var(--color-primary-active);outline:0}
.button--primary{border:var(--ui-control-border-width) solid var(--color-primary);background:var(--color-primary);color:var(--performance-button-primary-text)}
.empty-state{position:absolute;inset:var(--performance-assessment-drawer-empty-offset) var(--spacing-5) var(--spacing-5);display:flex;flex-direction:column;align-items:center;justify-content:center}
.empty-state :deep(.el-empty){padding:0}
.empty-state :deep(.el-empty__description){margin-top:var(--spacing-25)}
.create-anchor{position:relative;display:inline-flex}
.create-button{gap:var(--spacing-1);min-width:var(--performance-button-min-width);margin-top:var(--spacing-4);color:var(--color-primary-active);border-color:var(--color-primary)}
.create-button svg{width:var(--performance-action-menu-icon-size)}
.create-menu{position:absolute;z-index:5;top:var(--performance-assessment-create-menu-offset);left:0;display:flex;flex-direction:column;min-width:var(--performance-assessment-create-menu-width);padding:var(--spacing-1) 0;border:var(--ui-control-border-width) solid var(--perf-n-300);border-radius:var(--radius-md);background:var(--color-bg-card);box-shadow:var(--performance-assessment-menu-shadow)}
.create-menu button{height:var(--control-height);padding:calc(var(--spacing-25) / 2) var(--spacing-3);border:0;background:var(--color-bg-card);text-align:left;font:inherit;cursor:pointer}
.create-menu button:hover{background:var(--perf-n-200)}
.drawer-actions{display:flex;align-items:center;justify-content:space-between}
.drawer-actions .create-button{margin-top:var(--spacing-5)}
.created-list{margin-top:var(--spacing-4)}
.created-list h3{margin:0 0 var(--spacing-3);font-size:var(--font-size-md)}
.created-list > .created-item + .created-item{margin-top:var(--performance-content-option-card-list-gap)}
.drawer-footer{display:flex;flex-shrink:0;gap:var(--spacing-3);height:var(--performance-assessment-drawer-footer-height);padding:var(--spacing-4) var(--spacing-5);border-top:var(--ui-control-border-width) solid var(--color-border-light);box-sizing:border-box}
.modal-layer{z-index:2200;display:flex;align-items:center;justify-content:center;padding:var(--spacing-7) var(--performance-assessment-editor-viewport-inset-inline);box-sizing:border-box;background:var(--performance-assessment-editor-mask)}
.content-modal{display:flex;flex-direction:column;width:min(var(--performance-assessment-editor-max-width),calc(100vw - 2 * var(--performance-assessment-editor-viewport-inset-inline)));max-height:calc(100vh - 2 * var(--spacing-7));overflow:hidden;border-radius:var(--radius-lg);background:var(--color-bg-card);box-shadow:var(--performance-assessment-editor-shadow)}
.content-modal--work_summary{height:var(--performance-assessment-editor-summary-height)}
.content-modal--rating{height:var(--performance-assessment-editor-rating-height)}
.content-modal--custom{height:var(--performance-assessment-editor-custom-height)}
.modal-header{height:var(--ui-dialog-header-height);min-height:var(--ui-dialog-header-height);padding:0 var(--spacing-6)}
.modal-body{display:grid;grid-template-columns:1fr 1fr;flex:1;min-height:0}
.config-pane,.preview-pane{min-width:0;overflow:auto;padding:var(--spacing-25) var(--spacing-6) var(--spacing-3);box-sizing:border-box}
.config-pane{border-right:var(--ui-control-border-width) solid var(--perf-n-300)}
.form-field{display:block;margin-bottom:var(--performance-input-field-gap)}
.field-label{display:block;margin-bottom:var(--performance-input-label-gap);font-weight:600}
.field-label i,.type-field i{margin-left:var(--performance-required-mark-gap);color:var(--color-text-danger-strong);font-style:normal}
.form-field input,.form-field textarea{display:block;width:100%;height:var(--control-height);padding:var(--performance-input-padding-y) var(--input-padding-x);box-sizing:border-box;border:var(--ui-control-border-width) solid var(--control-border);border-radius:var(--control-radius);background:var(--color-bg-card);font:inherit;outline:0}
.form-field textarea{resize:vertical}
.form-field input:focus,.form-field textarea:focus{border-color:var(--color-primary)}
.invalid,.select-shell.invalid{border-color:var(--color-text-danger-strong)!important}
.field-error{display:block;margin-top:calc(var(--spacing-1) / 2);color:var(--color-text-danger-strong);font-size:var(--font-size-sm)}
.section-title{margin:calc(var(--spacing-1) / 2) 0 var(--spacing-2);font-size:var(--font-size-md)}
.config-box{border:var(--ui-control-border-width) solid var(--perf-n-300);border-radius:var(--radius-md)}
.config-box__heading{height:var(--performance-assessment-editor-row-height);padding:var(--spacing-25) var(--spacing-5);box-sizing:border-box;background:var(--perf-n-100);color:var(--perf-n-600)}
.form-field--inside,.inside-select{display:block;margin:var(--performance-input-field-gap) var(--spacing-5)}
.saved-item{display:grid;grid-template-columns:var(--page-title-size) 1fr var(--performance-icon-button-size);align-items:center;gap:var(--spacing-2);min-height:var(--performance-assessment-editor-row-height);padding:var(--spacing-2) var(--spacing-3);border-bottom:var(--ui-control-border-width) solid var(--perf-n-200)}
.drag-handle{width:var(--performance-icon-size);color:var(--color-text-placeholder);cursor:grab}
.saved-item button{display:grid;place-items:center;width:var(--performance-icon-button-size);height:var(--performance-icon-button-size);padding:var(--spacing-1);border:0;background:transparent;color:var(--color-text-placeholder)}
.saved-item button svg{width:var(--performance-action-menu-icon-size)}
.type-field{margin:var(--performance-input-field-gap) var(--spacing-5) var(--spacing-4);padding:0;border:0}
.type-field legend{margin-bottom:var(--spacing-2);font-weight:600}
.type-field label{margin-right:var(--spacing-5)}
.type-field input{width:var(--performance-workbench-editor-radio-size);height:var(--performance-workbench-editor-radio-size);margin:0 var(--spacing-1) 0 0;vertical-align:var(--performance-assessment-editor-radio-align);accent-color:var(--color-primary)}
.option-field{display:block}
.select-shell{position:relative;border:var(--ui-control-border-width) solid var(--control-border);border-radius:var(--control-radius)}
.select-shell.open{border-color:var(--color-primary)}
.select-shell>button{display:flex;align-items:center;justify-content:space-between;width:100%;height:var(--input-compact-height);padding:var(--performance-input-padding-y) var(--input-padding-x);border:0;border-radius:var(--control-radius);background:var(--color-bg-card);font:inherit;text-align:left}
.select-shell>button svg{width:var(--performance-action-menu-icon-size)}
.placeholder{color:var(--color-text-placeholder)}
.option-menu{position:absolute;z-index:10;top:var(--performance-assessment-editor-menu-offset);right:calc(-1 * var(--ui-control-border-width));left:calc(-1 * var(--ui-control-border-width));max-height:var(--performance-assessment-editor-menu-max-height);overflow:auto;padding:var(--spacing-1) 0;border:var(--ui-control-border-width) solid var(--perf-n-300);border-radius:var(--radius-md);background:var(--color-bg-card);box-shadow:var(--performance-assessment-menu-shadow)}
.option-menu>button{position:relative;display:flex;flex-direction:column;width:100%;min-height:var(--performance-assessment-editor-option-min-height);padding:calc(var(--spacing-3) / 2) var(--spacing-3);border:0;background:var(--color-bg-card);text-align:left;font:inherit}
.option-menu>button:hover:not(:disabled){background:var(--perf-n-200)}
.option-menu>button:disabled{color:var(--color-text-placeholder)}
.option-menu small{color:var(--color-text-placeholder)}
.option-menu em{position:absolute;right:var(--spacing-25);top:calc(var(--spacing-3) / 2);font-size:var(--font-size-xs);font-style:normal}
.option-empty{padding:var(--spacing-25);color:var(--color-text-placeholder);text-align:center}
.default-all{display:flex;align-items:center;gap:var(--spacing-2);margin:0 var(--spacing-5) var(--performance-input-field-gap)}
.add-button{display:flex;align-items:center;justify-content:center;gap:var(--spacing-1);width:100%;height:var(--performance-assessment-editor-add-height);margin-top:var(--spacing-2);border:0;background:var(--perf-n-100);color:var(--color-primary-active);font:inherit}
.add-button svg{width:var(--performance-action-menu-icon-size)}
.custom-added-items{display:flex;flex-direction:column;gap:var(--spacing-2);margin-top:var(--spacing-2)}
.custom-added-item{display:block;overflow:hidden}
.custom-added-item .config-box__heading{display:flex;align-items:center;justify-content:space-between}
.custom-added-item__name{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.custom-added-item button{display:grid;place-items:center;width:var(--performance-icon-button-size);height:var(--performance-icon-button-size);padding:var(--spacing-1);border:0;background:transparent;color:var(--color-text-placeholder);cursor:pointer}
.custom-added-item button:hover,.custom-added-item button:focus-visible{color:var(--color-text-danger-strong);background:var(--performance-assessment-editor-remove-hover-background);outline:0}
.custom-added-item button svg{width:var(--performance-action-menu-icon-size)}
.custom-added-item__tag-label{margin:var(--performance-input-field-gap) var(--spacing-5) var(--spacing-2);font-weight:600}
.custom-added-item__options{display:flex;flex-wrap:wrap;gap:var(--spacing-2);margin:0 var(--spacing-5) var(--performance-input-field-gap)}
.custom-added-item__options span{padding:calc(var(--spacing-1) / 2) var(--spacing-2);border-radius:var(--radius-sm);background:var(--perf-n-100);color:var(--perf-n-600)}
.preview-label{display:inline-block;margin-left:var(--performance-assessment-editor-preview-label-offset);padding:0 var(--spacing-1);background:var(--perf-n-200);font-weight:600}
.preview-root-header{margin-top:var(--page-title-line-height)}
.text-preview>strong,.rating-preview>strong{display:block;margin:var(--spacing-4) 0 var(--spacing-2)}
.rating-preview :deep(.performance-option-navigator){margin:var(--spacing-4) 0 0 var(--performance-assessment-editor-rating-preview-offset)}
.rating-select-preview{display:flex;align-items:center;justify-content:space-between;width:var(--performance-assessment-editor-rating-preview-width);height:var(--control-height);margin:var(--spacing-4) 0 0 var(--performance-assessment-editor-rating-preview-offset);padding:var(--spacing-1) var(--spacing-3);box-sizing:border-box;border-radius:var(--radius-md);background:var(--perf-n-100);color:var(--color-text-placeholder);font-size:var(--font-size-md);line-height:var(--performance-input-line-height)}
.rating-select-preview__arrow{display:block;flex:0 0 var(--spacing-3);width:var(--spacing-3);height:var(--spacing-3);color:var(--perf-n-600);overflow:hidden}
.modal-footer{display:flex;justify-content:flex-end;gap:var(--spacing-3);height:var(--performance-assessment-editor-footer-height);min-height:var(--performance-assessment-editor-footer-height);padding:var(--spacing-6);box-sizing:border-box;border-top:var(--ui-control-border-width) solid var(--perf-n-300)}
.success-toast{position:fixed;z-index:2300;top:var(--spacing-8);left:50%;display:flex;align-items:center;gap:var(--spacing-2);height:var(--performance-assessment-success-toast-height);padding:0 var(--spacing-5);border:var(--ui-control-border-width) solid var(--performance-assessment-success-toast-border);border-radius:var(--radius-lg);background:var(--performance-assessment-success-toast-background);box-shadow:var(--performance-assessment-success-toast-shadow);transform:translateX(-50%);font-weight:600}
.success-toast svg{width:var(--performance-icon-size);color:var(--performance-assessment-success-toast-icon)}
.toast-enter-active,.toast-leave-active{transition:opacity .15s,transform .15s}
.toast-enter-from,.toast-leave-to{opacity:0;transform:translate(-50%,calc(-1 * var(--spacing-2)))}
.expand-all-button{height:auto;margin-top:var(--spacing-5);padding:calc(var(--spacing-1) / 2) var(--spacing-2);border:0;border-radius:var(--radius-md);color:var(--perf-n-900);font:inherit}
.expand-all-button:hover,.expand-all-button:focus-visible{background:var(--perf-n-200);color:var(--perf-b-500)}
.expand-all-button :deep(.performance-button__content){gap:var(--spacing-1)}
.expand-all-button svg{display:block;width:var(--performance-action-menu-icon-size);height:var(--performance-action-menu-icon-size)}
.drawer-body:has(.created-list) {
  padding-inline-end: var(--spacing-25);
  scrollbar-gutter: stable;
}
.drawer-body:has(.created-list)::-webkit-scrollbar { width: var(--spacing-2); }
.created-item__leading { grid-area: 1 / 1; align-self: stretch; display: flex; align-items: center; justify-content: center; }
.created-item__title { display: block; font-weight: var(--performance-item-title-font-weight); line-height: var(--performance-item-title-line-height); }
.created-item__description { margin: 0; color: var(--perf-n-600); line-height: var(--performance-item-title-line-height); overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.created-item--unavailable .created-item__title { color: var(--color-text-disabled); }
.created-item:not(.created-item--unavailable):hover .created-item__title { color: var(--perf-b-500); }
.created-item__actions { display: flex; flex: none; align-items: center; gap: var(--spacing-3); }
.created-item__actions :deep(.performance-expand-button.is-neutral) {
  width: var(--performance-icon-button-size);
  height: var(--performance-icon-button-size);
  border-radius: var(--performance-button-radius);
  color: var(--performance-icon-button-color);
}
.created-item__edit, .created-item__delete { opacity: 0; pointer-events: none; }
.created-item:hover :is(.created-item__edit, .created-item__delete),
.created-item:has(:focus-visible) :is(.created-item__edit, .created-item__delete),
.created-item__delete.is-delete-anchor { opacity: initial; pointer-events: auto; }
.content-selection-restriction{margin:var(--spacing-3) 0 0;color:var(--color-text-secondary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}
</style>

<style>
.config-pane.is-display-only .saved-item{display:block}
.config-pane.is-display-only .config-box__heading{display:flex;justify-content:space-between}
.assessment-drawer button:disabled{opacity:.5;cursor:not-allowed}
.assessment-drawer .create-anchor{position:relative;display:inline-flex}
.assessment-drawer .create-button{display:inline-flex;align-items:center;justify-content:center;gap:var(--spacing-1);min-width:var(--performance-button-min-width);height:var(--control-height);margin-top:var(--spacing-4);padding:var(--spacing-1) var(--spacing-4);box-sizing:border-box;border:var(--ui-control-border-width) solid var(--color-primary);border-radius:var(--radius-md);background:var(--color-bg-card);color:var(--color-primary-active);font:inherit;cursor:pointer}
.assessment-drawer .create-button svg{width:var(--performance-action-menu-icon-size)}
.assessment-drawer .create-menu{position:absolute;z-index:5;top:var(--performance-assessment-create-menu-offset);left:0;display:flex;flex-direction:column;min-width:var(--performance-assessment-create-menu-width);padding:var(--spacing-1) 0;border:var(--ui-control-border-width) solid var(--perf-n-300);border-radius:var(--radius-md);background:var(--color-bg-card);box-shadow:var(--performance-assessment-menu-shadow)}
.assessment-drawer .create-menu button{height:var(--control-height);padding:calc(var(--spacing-25) / 2) var(--spacing-3);border:0;background:var(--color-bg-card);text-align:left;font:inherit;cursor:pointer}
.assessment-drawer .create-menu button:hover{background:var(--perf-n-200)}
.modal-layer .form-field{display:block;margin-bottom:var(--performance-input-field-gap)}
.modal-layer .form-field--inside{margin:var(--performance-input-field-gap) var(--spacing-5)}
.modal-layer .item-card+.item-card{margin-top:0}
.modal-layer .item-card.saved-item{display:block;min-height:0;margin-bottom:var(--spacing-2);padding:0;border:var(--ui-control-border-width) solid var(--perf-n-300);border-radius:var(--radius-md);background:var(--color-bg-card);box-sizing:border-box}
.modal-layer .item-card .config-box__heading{display:grid;grid-template-columns:1fr var(--performance-icon-size) 1fr;align-items:center;width:100%;height:var(--performance-assessment-editor-row-height);padding:calc(var(--spacing-3) / 2) var(--spacing-25);box-sizing:border-box;outline:0}
.modal-layer .item-card__title{justify-self:start;margin-right:var(--spacing-2)}
.modal-layer .drag-icon-slot{display:grid;place-items:center;width:var(--performance-icon-size);height:var(--performance-icon-size);color:var(--perf-n-600);transform:rotate(90deg)}
.modal-layer .drag-icon{display:block;width:var(--performance-icon-size);height:var(--performance-icon-size)}
.modal-layer .item-card__actions{grid-column:3;display:flex;justify-self:end;justify-content:flex-end;min-width:var(--performance-icon-button-size);margin-left:var(--spacing-2)}
.modal-layer .item-card__actions button{display:grid;place-items:center;width:var(--performance-icon-button-size);height:var(--performance-icon-button-size);padding:var(--spacing-1);border:0;background:transparent;color:var(--performance-icon-button-color);cursor:pointer}
.modal-layer .item-card__actions button:hover{border-radius:var(--radius-sm);background:var(--performance-icon-button-hover-background)}
.modal-layer .item-card__actions svg{width:var(--performance-action-menu-icon-size)}
.modal-layer .field-label{display:block;margin-bottom:var(--performance-input-label-gap);font-weight:600}
.modal-layer .field-label i{margin-left:var(--performance-required-mark-gap);color:var(--color-text-danger-strong);font-style:normal}
.modal-layer .form-field input,.modal-layer .form-field textarea{display:block;width:100%;height:var(--control-height);padding:var(--performance-input-padding-y) var(--input-padding-x);box-sizing:border-box;border:var(--ui-control-border-width) solid var(--control-border);border-radius:var(--control-radius);background:var(--color-bg-card);font:inherit;outline:0}
.modal-layer .form-field textarea{resize:vertical}
.modal-layer .form-field input:focus,.modal-layer .form-field textarea:focus{border-color:var(--color-primary)}
.modal-layer .form-field .invalid,.modal-layer .select-shell.invalid{border-color:var(--color-text-danger-strong)!important}
.modal-layer .field-error{display:block;margin-top:calc(var(--spacing-1) / 2);color:var(--color-text-danger-strong);font-size:var(--font-size-sm)}
.modal-layer .option-field{display:block}
.modal-layer .select-shell{position:relative;border:var(--ui-control-border-width) solid var(--control-border);border-radius:var(--control-radius)}
.modal-layer .select-shell.open{border-color:var(--color-primary)}
.modal-layer .select-shell>button{display:flex;align-items:center;justify-content:space-between;width:100%;height:var(--input-compact-height);padding:var(--performance-input-padding-y) var(--input-padding-x);border:0;border-radius:var(--control-radius);background:var(--color-bg-card);font:inherit;text-align:left}
.modal-layer .select-shell>button svg{width:var(--performance-action-menu-icon-size)}
.modal-layer .placeholder{color:var(--color-text-placeholder)}
.modal-layer .option-menu{position:absolute;z-index:10;top:var(--performance-assessment-editor-menu-offset);right:calc(-1 * var(--ui-control-border-width));left:calc(-1 * var(--ui-control-border-width));max-height:var(--performance-assessment-editor-menu-max-height);overflow:auto;padding:var(--spacing-1) 0;border:var(--ui-control-border-width) solid var(--perf-n-300);border-radius:var(--radius-md);background:var(--color-bg-card);box-shadow:var(--performance-assessment-menu-shadow)}
.modal-layer .option-menu>button{position:relative;display:flex;flex-direction:column;width:100%;min-height:var(--performance-assessment-editor-option-min-height);padding:calc(var(--spacing-3) / 2) var(--spacing-3);border:0;background:var(--color-bg-card);text-align:left;font:inherit}
.modal-layer .option-menu>button:hover:not(:disabled){background:var(--perf-n-200)}
.modal-layer .option-menu>button:disabled{color:var(--color-text-placeholder)}
.modal-layer .option-menu small{color:var(--color-text-placeholder)}
.modal-layer .option-menu em{position:absolute;right:var(--spacing-25);top:calc(var(--spacing-3) / 2);font-size:var(--font-size-xs);font-style:normal}
.modal-layer .option-empty{padding:var(--spacing-25);color:var(--color-text-placeholder);text-align:center}
.modal-layer .toggle{position:relative;width:var(--performance-switch-width);height:var(--performance-switch-height);padding:0;border:0;border-radius:var(--radius-lg);background:var(--color-border);cursor:pointer}
.modal-layer .toggle span{position:absolute;top:calc(var(--spacing-1) / 2);left:calc(var(--spacing-1) / 2);width:var(--performance-switch-handler-size);height:var(--performance-switch-handler-size);border-radius:50%;background:var(--color-bg-card)}
.modal-layer .toggle--on{background:var(--color-primary)}
.modal-layer .toggle--on span{left:calc(var(--performance-switch-width) - var(--performance-switch-handler-size) - var(--spacing-1) / 2)}
</style>

<style>
.modal-layer .add-button {
  display: flex;
  width: max-content;
  min-width: 0;
  height: var(--performance-button-line-height);
  margin: 0 auto;
  padding: calc(var(--spacing-1) / 2) var(--spacing-1);
  box-sizing: border-box;
  background: transparent;
  color: var(--color-primary-active);
  cursor: pointer;
  transition: background-color .12s ease, color .12s ease;
}
.modal-layer .add-button:hover {
  background: var(--performance-assessment-editor-add-hover-background);
  color: var(--color-primary);
}
.modal-layer .add-button:active {
  background: var(--performance-assessment-editor-add-active-background);
}
.modal-layer .add-area {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: var(--performance-assessment-editor-add-height);
  margin-top: 0;
  border-radius: var(--radius-sm);
  background: var(--perf-n-100);
}
.modal-layer .add-button:focus-visible {
  outline: calc(var(--spacing-1) / 2) solid var(--performance-assessment-editor-add-focus-color);
  outline-offset: var(--ui-control-border-width);
}
.modal-layer .item-card.is-dragging {
  opacity: .95;
  box-shadow: var(--performance-assessment-editor-drag-shadow);
}
.modal-layer .work-summary-list { overflow-anchor:none; }
.modal-layer.is-sorting,
.modal-layer.is-sorting * { cursor:grabbing!important; }
.modal-layer.is-sorting [data-rbd-drag-handle-context-id] { pointer-events:none; }
.drag-instruction {
  position: absolute;
  width: var(--ui-visually-hidden-size);
  height: var(--ui-visually-hidden-size);
  overflow: hidden;
  clip: rect(0,0,0,0);
  white-space: nowrap;
}
.sr-only {
  position: absolute;
  width: var(--ui-visually-hidden-size);
  height: var(--ui-visually-hidden-size);
  padding: 0;
  margin: calc(-1 * var(--ui-visually-hidden-size));
  overflow: hidden;
  clip: rect(0,0,0,0);
  white-space: nowrap;
  border: 0;
}
.tag-preview {
  width: 100%;
  margin-bottom: var(--spacing-3);
  box-sizing: border-box;
}
</style>
