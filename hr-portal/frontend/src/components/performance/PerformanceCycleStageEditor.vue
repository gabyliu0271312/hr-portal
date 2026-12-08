<template>
  <section ref="editor" class="cycle-stage-editor" aria-label="周期环节配置" :aria-busy="loading || undefined">
    <p v-if="!editable" class="stage-editor__status" role="status">项目启动中或已启动，周期环节配置不可修改。</p>
    <p v-if="loading" class="stage-editor__status" role="status">正在加载周期环节...</p>
    <p v-else-if="error" class="stage-editor__error" role="alert">{{ error }} <UiButton variant="link" @click="emit('retry')">重试</UiButton></p>
    <p v-else-if="!model.length" class="stage-editor__status" role="status">所选绩效模板暂无可配置的环节。</p>
    <template v-if="model.length">
      <PerformancePromptNotice type="info" multiline>
        <span>{{ editable ? '由于你选择了多个模板，为了确保绩效活动中各模板的评估任务能正确显示，系统已按规则对评估任务进行了自动分类。你可以按需对周期环节名称和分类进行调整。' : '已保存的周期环节会保留，仍可查看分组详情。' }}</span>
        <UiButton variant="link" class="stage-editor__help-link" aria-haspopup="dialog" @click="openHelp">查看周期环节在绩效评估的使用场景</UiButton>
      </PerformancePromptNotice>
      <div class="stage-editor__title">
        <h3>周期环节配置</h3>
        <UiButton variant="link" @click="toggleAll">{{ allCollapsed ? '展开详情' : '收起详情' }}</UiButton>
      </div>
      <UiSortableList :items="model" item-key="id" :disabled="!editable || disabled" @reorder="reorder" v-slot="{ item, index, dragging, itemStyle }">
        <PerformanceCycleStageCard
          :stage="item" :nodes="nodeMap" :templates="templateMap" :targets="compatibleTargets"
          :editable="editable" :sortable="editable && model.length > 1" :dragging="dragging" :disabled="disabled"
          :expanded="!collapsed.has(item.id)" :style="itemStyle" :data-sortable-index="index" :data-stage-id="item.id"
          @toggle="toggleStage(item.id)" @rename="rename(item.id, $event)" @move="(member, targetId) => move(item, member, targetId)"
        />
      </UiSortableList>
      <PerformanceCycleStageHelp v-model="helpOpen" />
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import UiButton from '@/components/ui/UiButton.vue'
import UiSortableList from '@/components/ui/UiSortableList.vue'
import type { PerformanceCycleStage, PerformanceCycleStageOptions } from '@/api/performance'
import PerformanceCycleStageCard from './PerformanceCycleStageCard.vue'
import PerformanceCycleStageHelp from './PerformanceCycleStageHelp.vue'
import PerformancePromptNotice from './PerformancePromptNotice.vue'

type Member = PerformanceCycleStage['members'][number]
const model = defineModel<PerformanceCycleStage[]>({ required: true })
const props = defineProps<{
  nodes: PerformanceCycleStageOptions['nodes']
  templates: { value: string; label: string }[]
  editable: boolean
  disabled: boolean
  loading: boolean
  error: string
}>()
const emit = defineEmits<{ retry: [] }>()
const editor = ref<HTMLElement>()
const helpOpen = ref(false)
const collapsed = ref(new Set<string>())
const allCollapsed = computed(() => model.value.every(stage => collapsed.value.has(stage.id)))
const keyOf = (member: Member) => `${member.template_id}:${member.node_id}`
const nodeMap = computed(() => new Map(props.nodes.map(node => [keyOf(node), node])))
const templateMap = computed(() => new Map(props.templates.map(template => [Number(template.value), template.label])))
function openHelp(event: MouseEvent) {
  ;(event.currentTarget as HTMLElement).focus()
  helpOpen.value = true
}
function toggleStage(id: string) {
  if (!collapsed.value.delete(id)) collapsed.value.add(id)
}
function toggleAll() {
  collapsed.value = new Set(allCollapsed.value ? [] : model.value.map(stage => stage.id))
}
function compatibleTargets(source: PerformanceCycleStage, member: Member) {
  const key = nodeMap.value.get(keyOf(member))?.compatibility_key
  return key ? model.value.filter(stage => stage.id !== source.id && stage.members.length && stage.members.every(other => other.template_id !== member.template_id && nodeMap.value.get(keyOf(other))?.compatibility_key === key)) : []
}
function rename(id: string, name: string) {
  if (!props.editable || props.disabled) return
  model.value = model.value.map(stage => stage.id === id ? { ...stage, name } : stage)
}
function reorder(from: number, to: number) {
  if (!props.editable || props.disabled) return
  const stages = [...model.value]
  const [stage] = stages.splice(from, 1)
  if (!stage) return
  stages.splice(to, 0, stage)
  model.value = stages
}
function move(source: PerformanceCycleStage, member: Member, targetId?: string) {
  if (!props.editable || props.disabled) return
  const node = nodeMap.value.get(keyOf(member))
  if (!node || (targetId ? !compatibleTargets(source, member).some(stage => stage.id === targetId) : source.members.length < 2)) return
  const stages = model.value.map(stage => stage.id === source.id
    ? { ...stage, members: stage.members.filter(other => keyOf(other) !== keyOf(member)) }
    : stage.id === targetId ? { ...stage, members: [...stage.members, member] } : stage).filter(stage => stage.members.length)
  if (!targetId) {
    let index = 1
    while (stages.some(stage => stage.id === `stage-custom-${index}`)) index++
    targetId = `stage-custom-${index}`
    stages.splice(stages.findIndex(stage => stage.id === source.id) + 1, 0, { id: targetId, name: node.name, members: [member] })
  }
  collapsed.value.delete(targetId)
  model.value = stages
  void nextTick(() => stageCard(targetId)?.querySelector<HTMLElement>('[data-stage-toggle]')?.focus())
}
function stageCard(id?: string) {
  return [...(editor.value?.querySelectorAll<HTMLElement>('[data-stage-id]') || [])].find(card => card.dataset.stageId === id)
}
function validate() {
  if (!props.editable) return true
  const invalid = model.value.find(stage => !stage.name.trim())
  if (!invalid) return true
  collapsed.value.delete(invalid.id)
  void nextTick(() => stageCard(invalid.id)?.querySelector<HTMLInputElement>('input')?.focus())
  return false
}
defineExpose({ validate })
</script>

<style scoped>
.cycle-stage-editor { margin-bottom: var(--spacing-4); font: var(--font-weight-normal) var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
.stage-editor__title { display: flex; align-items: center; justify-content: space-between; gap: var(--spacing-2); margin: var(--spacing-3) 0 var(--spacing-2); }
.stage-editor__title h3 { margin: 0; font-size: inherit; }
.stage-editor__help-link { display: inline; height: auto; max-width: 100%; color: var(--color-link); font: inherit; text-align: start; white-space: normal; }
.stage-editor__help-link :deep(.performance-button__content) { display: inline; }
.stage-editor__status, .stage-editor__error { margin: var(--spacing-2) 0; color: var(--color-text-secondary); }
.stage-editor__error { color: var(--performance-field-error-color); }
</style>
