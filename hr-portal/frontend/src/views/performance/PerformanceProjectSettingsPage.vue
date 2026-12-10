<template>
  <div class="project-settings-page">
    <UiPageHeader :title="projectName || '新建项目'" @back="goBack">
      <template #subtitle><span v-if="savedView" class="project-status-badge">{{ savedStatusLabel }}</span></template>
      <template #actions>
        <UiStepFlow :steps="steps" :current-step="currentStep" aria-label="项目设置步骤" />
        <UiButton v-if="currentStep > 0" variant="secondary" :disabled="saving || basicDialogSaving || flowSaving || checkingNext || conflicts.removing.value" @click="currentStep--">上一步</UiButton>
        <UiButton variant="primary" :disabled="saving || basicDialogSaving || flowSaving || checkingNext || conflicts.removing.value" @click="nextStep">{{ currentStep === steps.length - 1 ? (projectStatus === 'STARTED' ? '保存' : '完成') : '下一步' }}</UiButton>
      </template>
    </UiPageHeader>

    <main class="project-settings-content">
      <PerformanceContentSurface class="settings-surface">
      <section v-if="currentStep === 0" class="settings-card" aria-labelledby="project-info-title">
        <div class="card-heading"><h1 id="project-info-title">基本信息</h1><PerformanceIconButton v-if="savedView" icon="EditOutlined" label="编辑基本信息" text="编辑" variant="outlined" @click="openBasicEditor" /></div>
        <div class="basic-grid">
          <PerformanceFormItem label="项目名称" :invalid="Boolean(infoErrors.name)" :error-message="infoErrors.name" error-id="project-settings-name-error"><div v-if="savedView" class="basic-value project-name" :title="form.name">{{ form.name }}</div><input v-else v-model.trim="form.name" class="ui-field-state" aria-label="项目名称" maxlength="128" :aria-invalid="Boolean(infoErrors.name)" aria-describedby="project-settings-name-error" /></PerformanceFormItem>
          <div class="basic-field"><span class="basic-label">谁可管理人员绩效数据</span><div v-if="savedView" class="basic-value administrator-tags"><PerformanceSelectTag v-for="manager in dataManagerTags" :key="manager.value" :label="manager.label" :closable="false" /></div><input v-else v-model="administratorsText" class="ui-field-state" aria-label="谁可管理人员绩效数据" placeholder="例如：HRBP" /></div>
        </div>
      </section>

      <PerformanceProjectTemplateField
        v-if="currentStep === 0"
        :model-value="form.template_id"
        :templates="templates"
        :loading="templateLoading"
        :error="templateError"
        :validation-error="infoErrors.template"
        :disabled="saving || projectStatus === 'STARTED'"
        @update:model-value="selectTemplate"
        @retry="loadTemplates"
      />

      <section v-if="currentStep === 0 && form.template_id" class="settings-card" aria-labelledby="people-title">
        <h2 id="people-title">被评估人<span class="required">*</span></h2>
        <p class="hint">可圈定被评估人范围。同一评估周期中，每名被评估人只能参与 1 次「绩效评估」。</p>
        <div class="audience-summary">
          <h3>符合条件的员工，共计 {{ previewSummary.matched_count }}人</h3>
          <p><button type="button" :disabled="previewLoading" @click="openAudiencePreview('task')">{{ previewSummary.task_generation_count }}</button>名人员生成评估任务，并纳入报表统计<span v-if="previewSummary.report_only_count">；<button type="button" :disabled="previewLoading" @click="openAudiencePreview('report_only')">{{ previewSummary.report_only_count }}</button>名离职人员不生成评估任务，仅纳入报表统计</span></p>
        </div>
        <p v-if="audienceLocked" class="hint" role="status">项目已启动，被评估人条件不可修改。如需调整人员，请前往前台「项目管理」。</p>
        <PerformanceAudienceConflictNotice v-if="!audienceLocked" :total="conflicts.total.value" :loading="conflicts.loading.value" :removing="conflicts.removing.value" :error="conflicts.error.value" :disabled="saving || basicDialogSaving || checkingNext" @view="openConflictPreview" @remove="removeConflicts" @retry="conflicts.check()" />
        <PerformanceAudienceRuleEditor
          :model-value="form.evaluator_rules.groups"
          @update:model-value="updateAudienceGroups"
          :allowed-fields="[...REVIEWEE_CONDITION_FIELDS]"
          :snapshot-options="evaluatorOptions"
          :organization-tree="evaluatorOptions.organization_tree"
          :person-options="evaluatorOptions.people"
          :employee-type-options="evaluatorOptions.employee_types"
          :hire-date-range="evaluatorOptions.hire_date_range"
          :disabled="saving || audienceLocked || conflicts.removing.value || checkingNext"
          :highlight-invalid="infoSubmitted && !audienceLocked"
          :error="infoErrors.audience"
          group-delete-outside
          @open-options="loadEvaluatorOptions"
        >
          <template #group-heading-extra="{ index }">
            <span class="performance-audience-rule-editor__group-count">同时满足以下条件：<button class="performance-audience-rule-editor__count-link" type="button" :disabled="saving || previewSummary.group_counts[index] == null" @click="openAudiencePreview('matched', index)">{{ previewSummary.group_counts[index] ?? 0 }}</button></span>
          </template>
        </PerformanceAudienceRuleEditor>
      </section>
      <p v-if="currentStep === 0 && validationError" class="error" role="alert">{{ validationError }}</p>

      <section v-if="currentStep === 1" class="settings-card flow-card" aria-labelledby="flow-title" :inert="saving || flowSaving">
        <h1 id="flow-title">流程设置</h1>
        <p class="hint">流程环节根据第一步选择的绩效模板加载。校准阶段和规则的修改需通过向导校验后才会保存。</p>
        <PerformanceProjectFlowSettings
          v-if="form.template_id"
          v-model="form.flow_settings"
          v-model:notify-on-save="notifyCalibrators"
          :nodes="workflowNodes"
          :project-id="projectId"
          :cycle-id="cycleId"
          :project-payload="payload()"
          :saved-flow-settings="rawBaseline?.flow_settings"
          :baseline-flow-settings="displayBaseline?.flow_settings"
          :project-status="projectStatus"
          :editing-policy="editingPolicy"
          :calibration-base-digest="calibrationBaseDigest"
          @saved="flowSaved"
          @pending-change="flowPending = $event"
          :distribution-assessment-options="distributionAssessmentOptions"
          :people-options="evaluatorOptions.people"
          :employee-type-options="evaluatorOptions.employee_types"
          :organization-tree="evaluatorOptions.organization_tree"
          :hire-date-range="evaluatorOptions.hire_date_range"
          :position-level-options="evaluatorOptions.position_levels"
          @open-options="loadEvaluatorOptions"
          :evaluated-count="evaluatedCount"
          :loading="flowLoading"
          :error="flowError"
          :show-opening-error="openingError"
          :show-calibration-error="flowValidationSubmitted"
          @saving-change="flowSaving = $event"
          :manual-result-opening-enabled="manualResultOpeningEnabled"
          :manual-opening-setting-loaded="manualOpeningSettingLoaded"
        />
        <div v-if="manualOpeningError" class="flow-setting-error" role="alert">
          <span>{{ manualOpeningError }}</span>
          <UiButton variant="secondary" size="small" @click="loadManualOpeningSetting">重新加载</UiButton>
        </div>
        <p v-if="!form.template_id" class="flow-summary">请先返回基本信息选择绩效模板</p>
        <p v-if="validationError" class="error" role="alert">{{ validationError }}</p>
      </section>

      <section v-if="currentStep === 2" class="settings-card time-card" aria-labelledby="date-title">
        <h1 id="date-title">设置各环节起止时间</h1>
        <p class="hint">针对每个环节，可以自定义设置各环节内任务开展与完成的起止时间</p>
        <PerformanceProjectTimeSettings
          v-model="form.flow_settings.node_times"
          :show-validation="timeValidationSubmitted"
          :baseline-flow-settings="rawBaseline?.flow_settings"
          :project-status="projectStatus"
          :node-settings="form.flow_settings.node_settings"
          :nodes="workflowNodes"
          :loading="flowLoading"
          :error="flowError"
        />
      </section>
    </PerformanceContentSurface>
    </main>
    <PerformanceConfirmDialog
      v-model="resultTimeConfirmOpen"
      appearance="result-opening"
      confirm-variant="primary"
      message="确定修改查看绩效结果的开始时间吗？"
      description="确定修改后，对于仍未开通结果但符合开通条件的成员，系统将自动开通他们的结果；对于已开通结果的成员，将继续维持已开通的状态。"
      cancel-text="取消"
      confirm-text="确定"
      :loading="saving"
      @confirm="finishTimeStep(true)"
    ><template #icon><InfoFilledIcon /></template></PerformanceConfirmDialog>
    <PerformanceConfirmDialog v-model="leaveConfirmOpen" message="修改尚未保存，确定离开此页面吗？" cancel-text="继续编辑" confirm-text="离开" confirm-variant="primary" @confirm="confirmLeave" />
    <p v-if="notice" class="page-notice" role="alert">{{ notice }}</p>
    <PerformanceTaskOverlay v-model="audiencePreviewOpen" :title="audiencePreviewTitle" :description="audiencePreviewDescription" @close="audiencePreviewOpen = false">
      <PerformanceReminderPanel v-if="audiencePreviewOpen" :context="audiencePreviewContext" :provider="audiencePreviewProvider" mode="preview" @loaded="audiencePreviewTotal = $event" />
    </PerformanceTaskOverlay>
    <PerformanceProjectDialog
      v-model="basicDialogOpen"
      mode="edit"
      :project="basicDialogProject"
      :evaluator-options="evaluatorOptions"
      :can-submit="Boolean(projectId)"
      :saving="basicDialogSaving"
      @open-options="loadEvaluatorOptions"
      @submit="saveBasicInfo"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { usePerformanceProjectContextStore } from '@/stores/performanceProjectContext'
import InfoFilledIcon from '@/components/performance/InfoFilledIcon.vue'
import PerformanceConfirmDialog from '@/components/performance/PerformanceConfirmDialog.vue'
import PerformanceFormItem from '@/components/performance/PerformanceFormItem.vue'
import UiPageHeader from '@/components/ui/UiPageHeader.vue'
import UiButton from '@/components/ui/UiButton.vue'
import PerformanceIconButton from '@/components/performance/PerformanceIconButton.vue'
import PerformanceSelectTag from '@/components/performance/PerformanceSelectTag.vue'
import UiStepFlow from '@/components/ui/UiStepFlow.vue'
import PerformanceProjectDialog from '@/components/performance/PerformanceProjectDialog.vue'
import PerformanceContentSurface from '@/components/performance/PerformanceContentSurface.vue'
import PerformanceAudienceConflictNotice from '@/components/performance/PerformanceAudienceConflictNotice.vue'
import { usePerformanceAudienceConflicts } from '@/components/performance/usePerformanceAudienceConflicts'
import PerformanceAudienceRuleEditor from '@/components/performance/PerformanceAudienceRuleEditor.vue'
import PerformanceProjectTemplateField from '@/components/performance/PerformanceProjectTemplateField.vue'
import { REVIEWEE_CONDITION_FIELDS, isDateConditionField, validHireDateCondition } from '@/components/performance/performanceConditionFields'
import PerformanceTaskOverlay from '@/components/performance/PerformanceTaskOverlay.vue'
import PerformanceReminderPanel from '@/components/performance/PerformanceReminderPanel.vue'
import type { ReminderProvider } from '@/components/performance/performanceReminder'
import { performanceOtherSettingsApi, performanceProjectApi, type PerformanceCycleProjectShell, type PerformanceDistributionAssessmentOption, type PerformanceProjectFlowSettings as ProjectFlowSettings, type PerformanceProjectPayload, type PerformanceProjectTemplate, type PerformanceWorkflowNode, type PerformanceEvaluatorOptions, type PerformanceEvaluatorPreviewPayload, type PerformanceEvaluatorPreviewSummary } from '@/api/performance'
import PerformanceProjectFlowSettings from '@/components/performance/PerformanceProjectFlowSettings.vue'
import PerformanceProjectTimeSettings from '@/components/performance/PerformanceProjectTimeSettings.vue'
import { initializeProjectFlow, ensureCalibrationPhaseIds, syncCalibrationPhaseTimes, projectNodeTimeError, projectTimeTimestamp, projectCalibrationRangeError, changedProjectSettings, projectSettingsEqual, projectFlowWithLocalTimes, calibrationOperations, calibrationHasNewPhases, type ProjectSettingsResponse, type ProjectSettingsPatch } from '@/components/performance/performanceProjectCalibration'
import PerformanceDateTimeField from '@/components/performance/PerformanceDateTimeField.vue'
import { shanghaiLocalToUtcIso, utcToShanghaiLocal } from '@/utils/datetime'

const route = useRoute(); const router = useRouter()
const projectId = computed(() => Number(route.params.id || 0) || null)
const cycleId = computed(() => Number(route.params.cycleId || 0) || null)
const evaluatorOptions = ref<PerformanceEvaluatorOptions>({ organization_tree: [], people: [], employee_types: [] })
const evaluatorOptionsLoaded = ref(false)
const evaluatorOptionsLoading = ref(false)
const previewLoading = ref(false)
const previewSummary = ref<PerformanceEvaluatorPreviewSummary>({ matched_count: 0, task_generation_count: 0, report_count: 0, report_only_count: 0, group_counts: [] })
const audiencePreviewOpen = ref(false)
const audiencePreviewKind = ref<'matched' | 'task' | 'report_only' | 'conflicts'>('matched')
const checkingNext = ref(false)
let previewRevision = 0
const audiencePreviewGroup = ref<number | null>(null)
const audiencePreviewTotal = ref(0)
const savedView = ref(false); const currentStep = ref(0); const saving = ref(false); const notice = ref(''); const validationError = ref(''); const templateLoading = ref(false); const templates = ref<PerformanceProjectTemplate[]>([]); const basicDialogOpen = ref(false); const basicDialogSaving = ref(false); const basicDialogProject = ref<PerformanceCycleProjectShell | null>(null)
const templateError = ref('')
const workflowNodes = ref<PerformanceWorkflowNode[]>([]); const distributionAssessmentOptions = ref<PerformanceDistributionAssessmentOption[]>([]); const flowLoading = ref(false); const flowError = ref(''); const openingError = ref(false); const evaluatedCount = ref(0); const projectStatus = ref('DRAFT'); const savedNodeTimeKeys = ref(new Set<string>()); const manualResultOpeningEnabled = ref(true); const manualOpeningSettingLoaded = ref(false); const manualOpeningError = ref('')
const configurationCompleted = ref(false)
const copyAudience = cycleId.value && projectId.value ? usePerformanceProjectContextStore().takeProjectCopyAudience(cycleId.value, projectId.value) : null
const rawBaseline = ref<PerformanceProjectPayload | null>(null)
const displayBaseline = ref<PerformanceProjectPayload | null>(null)
const editingPolicy = ref<ProjectSettingsResponse['editing_policy']>()
const calibrationBaseDigest = ref<string>()
const notifyCalibrators = ref(false)
const flowPending = ref(false)
const flowSaving = ref(false)
const infoSubmitted = ref(false)
const flowValidationSubmitted = ref(false)
const leaveConfirmOpen = ref(false)
const resultTimeConfirmOpen = ref(false)
let leaveTarget: Parameters<typeof router.push>[0] = { name: 'PerformanceCycles' }
let leaving = false
const infoErrors = computed(() => ({
  name: infoSubmitted.value && !form.name.trim() ? '项目名称不能为空' : '',
  template: infoSubmitted.value && !form.template_id ? '请选择绩效模板' : '',
  audience: infoSubmitted.value && !audienceLocked.value && !previewRulesValid() ? '请完善被评估人筛选条件' : '',
}))
const dirty = computed(() => Boolean(displayBaseline.value && !projectSettingsEqual(displayBaseline.value, payload()) || flowPending.value || basicDialogOpen.value))
function showSaved(finalStep = false) {
  notice.value = ''
  ElMessage.success({ message: '保存成功', customClass: finalStep ? 'performance-submit-toast performance-submit-toast--compact' : 'performance-submit-toast', offset: 40, duration: 3000 })
}
function calibrationMissing() { return workflowNodes.value.some(node => { if (node.node_type !== 'calibration') return false; const phases = form.flow_settings.node_settings[workflowNodeKey(node)]?.calibration?.phases; return !phases?.length || phases.some(phase => !phase.rules?.length) }) }
const steps = [{ key: 'info', label: '项目信息' }, { key: 'flow', label: '流程设置' }, { key: 'time', label: '起止时间' }]
const form = reactive<{ name: string; description: string; administrators: string[]; template_id: number | null; start_at: string; end_at: string; evaluator_rules: NonNullable<PerformanceProjectPayload['evaluator_rules']>; flow_settings: ProjectFlowSettings }>({ name: '', description: '', administrators: [], template_id: null, start_at: '', end_at: '', evaluator_rules: { groups: [{ conditions: [{ field: '', operator: 'include', values: [] }] }] }, flow_settings: { node_settings: {}, node_times: {} } })
const administratorsText = computed({ get: () => form.administrators.join('、'), set: value => { form.administrators = value.split(/[、,，]/).map(item => item.trim()).filter(Boolean) } })
const dataManagerTags = computed(() => (basicDialogProject.value?.data_managers ?? []).map(value => ({ value, label: value === 'PROJECT_ADMIN' ? '项目管理员' : 'HRBP' })))
const projectName = computed(() => form.name)
const audienceLocked = computed(() => projectStatus.value === 'STARTED' || projectStatus.value === 'ARCHIVED')
const conflicts = usePerformanceAudienceConflicts(() => cycleId.value && form.template_id && !audienceLocked.value && previewRulesValid() ? { cycleId: cycleId.value, payload: previewPayload() } : null)
function updateAudienceGroups(groups: typeof form.evaluator_rules.groups) {
  if (!saving.value && !audienceLocked.value && !conflicts.removing.value && !checkingNext.value) form.evaluator_rules.groups = groups
}
const savedStatusLabel = computed(() => projectStatus.value === 'STARTED' ? '已启动' : projectStatus.value === 'ARCHIVED' ? '已结束' : configurationCompleted.value ? '待启动' : '待完成配置')
const audiencePreviewTitle = computed(() => audiencePreviewKind.value === 'conflicts' ? '重复参与绩效评估的员工' : audiencePreviewGroup.value == null ? '符合条件的员工' : `范围 ${audiencePreviewGroup.value + 1} 符合条件的员工`)
const audiencePreviewDescription = computed(() => `${audiencePreviewKind.value === 'conflicts' ? '已在本周期其他项目参与绩效评估' : audiencePreviewKind.value === 'task' ? '生成评估任务并纳入报表统计' : audiencePreviewKind.value === 'report_only' ? '不生成评估任务，仅纳入报表统计' : '符合当前筛选条件'}，共计 ${audiencePreviewTotal.value} 人`)
const audiencePreviewContext = computed(() => ({ projectId: projectId.value || 0, cycleId: cycleId.value || 0, nodeId: 'evaluator-preview', nodeType: 'preview', reviewType: 'evaluator_preview', title: audiencePreviewTitle.value, sectionTitle: audiencePreviewTitle.value }))
const dateError = computed(() => Boolean(form.start_at && form.end_at && form.end_at <= form.start_at))
function workflowNodeKey(node: PerformanceWorkflowNode) { return node.node_id || `${node.node_type}-${node.order}` }
watch(() => form.flow_settings, settings => { ensureCalibrationPhaseIds(settings.node_settings); syncCalibrationPhaseTimes(settings.node_settings, settings.node_times) }, { deep: true })
let previewTimer: ReturnType<typeof setTimeout> | undefined
watch(() => JSON.stringify([cycleId.value, projectId.value, form.evaluator_rules, basicDialogProject.value?.scope_rules]), () => { ++previewRevision; audiencePreviewOpen.value = false; if (previewTimer) clearTimeout(previewTimer); previewTimer = setTimeout(() => { void loadAudiencePreview() }, 200) }, { flush: 'sync' })
const timeValidationSubmitted = ref(false)
function openBasicEditor() { if (!projectId.value) return; basicDialogProject.value = { ...basicDialogProject.value, id: projectId.value, project_ref: basicDialogProject.value?.project_ref || '', name: form.name, description: form.description || null, administrators: [...form.administrators], status: projectStatus.value, evaluated_count: evaluatedCount.value }; basicDialogOpen.value = true }
async function saveBasicInfo(value: PerformanceProjectPayload) {
  if (!projectId.value || !basicDialogProject.value) return
  const oldBasic = { scope_limited: false, scope_rules: { groups: [] }, ...basicDialogProject.value }
  const patch = Object.fromEntries(Object.entries(value).filter(([key, next]) => !(audienceLocked.value && ['evaluator_rules', 'scope_rules', 'scope_limited', 'scope_employee_nos'].includes(key)) && !projectSettingsEqual((oldBasic as any)[key], next))) as ProjectSettingsPatch
  if (!Object.keys(patch).length) { basicDialogOpen.value = false; return }
  basicDialogSaving.value = true
  try {
    await performanceProjectApi.update(projectId.value, patch)
    const pendingAudience = !projectSettingsEqual(displayBaseline.value?.evaluator_rules, payload().evaluator_rules) ? JSON.parse(JSON.stringify(form.evaluator_rules)) : null
    const previousFlow = { display: displayBaseline.value?.flow_settings, raw: rawBaseline.value?.flow_settings, digest: calibrationBaseDigest.value, policy: editingPolicy.value }
    const pendingFlow = !projectSettingsEqual(previousFlow.display, payload().flow_settings) ? JSON.parse(JSON.stringify(form.flow_settings)) : null
    const previousTemplate = form.template_id
    basicDialogOpen.value = false
    await loadProject()
    if (workflowNodes.value.length) initializeProjectFlow(workflowNodes.value, form.flow_settings)
    displayBaseline.value = JSON.parse(JSON.stringify(payload()))
    if (pendingAudience) form.evaluator_rules = pendingAudience
    if (pendingFlow && previousTemplate === form.template_id) {
      form.flow_settings = pendingFlow
      if (rawBaseline.value) rawBaseline.value.flow_settings = previousFlow.raw
      if (displayBaseline.value) displayBaseline.value.flow_settings = previousFlow.display
      calibrationBaseDigest.value = previousFlow.digest
      editingPolicy.value = previousFlow.policy
    }
  } catch (error: any) { notice.value = error?.response?.data?.detail?.message || error?.response?.data?.detail || '基本信息保存失败' }
  finally { basicDialogSaving.value = false }
}
function toInputTime(value: string | null) { return value ? (utcToShanghaiLocal(value) || '') : '' }
function toLocalNodeTimes(times: Record<string, any>) {
  const result: Record<string, any> = {}
  for (const [nodeId, timing] of Object.entries(times || {})) {
    const next = { ...(timing || {}) }
    for (const field of ['start_at', 'end_at', 'appeal_deadline']) {
      if (typeof next[field] === 'string' && next[field]) next[field] = /[zZ]|[+-]\d{2}:?\d{2}$/.test(next[field]) ? (utcToShanghaiLocal(next[field]) || next[field].slice(0, 16)) : next[field].slice(0, 16)
    }
    if (next.phase_times && typeof next.phase_times === 'object') {
      next.phase_times = Object.fromEntries(Object.entries(next.phase_times).map(([phaseId, phaseTiming]: [string, any]) => {
        const phase = { ...(phaseTiming || {}) }
        for (const field of ['start_at', 'end_at']) {
          if (typeof phase[field] === 'string' && phase[field]) phase[field] = /[zZ]|[+-]\d{2}:?\d{2}$/.test(phase[field]) ? (utcToShanghaiLocal(phase[field]) || phase[field].slice(0, 16)) : phase[field].slice(0, 16)
        }
        return [phaseId, phase]
      }))
    }
    result[nodeId] = next
  }
  return result
}
function toUtcNodeTimes(times: Record<string, any>) {
  const result: Record<string, any> = {}
  for (const [nodeId, timing] of Object.entries(times || {})) {
    const next = { ...(timing || {}) }
    for (const field of ['start_at', 'end_at', 'appeal_deadline']) {
      if (typeof next[field] === 'string' && next[field]) next[field] = shanghaiLocalToUtcIso(next[field]) || next[field]
    }
    if (next.phase_times && typeof next.phase_times === 'object') {
      next.phase_times = Object.fromEntries(Object.entries(next.phase_times).map(([phaseId, phaseTiming]: [string, any]) => {
        const phase = { ...(phaseTiming || {}) }
        for (const field of ['start_at', 'end_at']) {
          if (typeof phase[field] === 'string' && phase[field]) phase[field] = shanghaiLocalToUtcIso(phase[field]) || phase[field]
        }
        return [phaseId, phase]
      }))
    }
    result[nodeId] = next
  }
  return result
}
function validate() {
  infoSubmitted.value = true
  validationError.value = dateError.value ? '项目截止时间必须晚于开始时间' : ''
  return !Object.values(infoErrors.value).some(Boolean) && !validationError.value
}
function payload(): PerformanceProjectPayload { return { name: form.name.trim(), description: form.description.trim() || null, administrators: form.administrators, template_id: form.template_id, start_at: form.start_at ? shanghaiLocalToUtcIso(form.start_at) : null, end_at: form.end_at ? shanghaiLocalToUtcIso(form.end_at) : null, ...(audienceLocked.value ? {} : { evaluator_rules: { groups: form.evaluator_rules.groups.map(group => ({ conditions: group.conditions.map(condition => { const values = Array.isArray(condition.values) ? condition.values : String(condition.values).split(/[、,，]/).map(value => value.trim()).filter(Boolean); return { ...condition, values } }) })) } }), flow_settings: { ...form.flow_settings, node_times: toUtcNodeTimes(form.flow_settings.node_times) } } }
function previewPayload(kind: 'matched' | 'task' | 'report_only' = 'matched', groupIndex: number | null = null): PerformanceEvaluatorPreviewPayload {
  return {
    project_id: projectId.value,
    evaluator_rules: form.evaluator_rules,
    scope_rules: basicDialogProject.value?.scope_rules || { groups: [] },
    group_index: groupIndex,
    list_kind: kind,
  }
}
function previewRulesValid() {
  return Boolean(cycleId.value && form.evaluator_rules.groups.length && form.evaluator_rules.groups.every(group => group.conditions.length && group.conditions.every(condition => condition.field && condition.values.length && (!isDateConditionField(condition.field) || validHireDateCondition(condition.operator, condition.values)))))
}
async function loadAudiencePreview() {
  const request = ++previewRevision
  if (!cycleId.value || (!audienceLocked.value && !previewRulesValid())) { previewLoading.value = false; previewSummary.value = { matched_count: 0, task_generation_count: 0, report_count: 0, report_only_count: 0, group_counts: [] }; return }
  previewLoading.value = true
  try { const summary = await performanceProjectApi.previewEvaluators(cycleId.value, previewPayload()); if (request === previewRevision) previewSummary.value = summary }
  catch (error: any) { if (request === previewRevision) notice.value = error?.response?.data?.detail || '被评估人人数加载失败，请稍后重试' }
  finally { if (request === previewRevision) previewLoading.value = false }
}
function openConflictPreview() {
  if (conflicts.loading.value || conflicts.removing.value || !conflicts.total.value) return
  audiencePreviewKind.value = 'conflicts'
  audiencePreviewGroup.value = null
  audiencePreviewTotal.value = conflicts.total.value
  audiencePreviewOpen.value = true
}
async function removeConflicts() {
  if (audienceLocked.value || saving.value || checkingNext.value) return
  const result = await conflicts.exclude()
  if (!result) return
  const people = new Map(evaluatorOptions.value.people.map(person => [person.value, person]))
  result.people.forEach(person => people.set(person.value, person))
  evaluatorOptions.value = { ...evaluatorOptions.value, people: [...people.values()] }
  form.evaluator_rules = result.evaluator_rules
  await conflicts.check()
  await loadAudiencePreview()
}
function openAudiencePreview(kind: 'matched' | 'task' | 'report_only', groupIndex: number | null = null) {
  audiencePreviewKind.value = kind
  audiencePreviewGroup.value = groupIndex
  audiencePreviewTotal.value = groupIndex != null ? previewSummary.value.group_counts[groupIndex] ?? 0 : kind === 'task' ? previewSummary.value.task_generation_count : kind === 'report_only' ? previewSummary.value.report_only_count : previewSummary.value.matched_count
  audiencePreviewOpen.value = true
}
const audiencePreviewProvider: ReminderProvider = async query => {
  if (!cycleId.value) return { items: [], total: 0, columns: [], capabilities: { canRemind: false, canAuthorize: false, canTransfer: false, canExport: false } }
  const result = audiencePreviewKind.value === 'conflicts'
    ? await performanceProjectApi.evaluatorConflictPeople(cycleId.value, previewPayload(), query.keyword.trim(), query.page, query.pageSize, ...(query.employeeNo ? [query.employeeNo] as const : []))
    : await performanceProjectApi.previewEvaluatorPeople(cycleId.value, previewPayload(audiencePreviewKind.value, audiencePreviewGroup.value), query.keyword.trim(), query.page, query.pageSize, ...(query.employeeNo ? [query.employeeNo] as const : []))
  return {
    items: result.items.map(person => ({ ...person, task_id: person.employee_no, job_sequence: null, position_level: null, hire_date: null, department: person.department, employee_type: null, employment_status: person.live_employment_status ?? person.employment_status ?? null, due_at: null, selectable: false })),
    total: result.total,
    columns: [
      { key: 'display_name', label: '姓名', locked: true, visibleByDefault: true, minWidth: 160 },
      { key: 'employment_status', label: '当前在职状态', visibleByDefault: true, minWidth: 140 },
      { key: 'direct_supervisor', label: '直属上级', visibleByDefault: true, minWidth: 160 },
      { key: 'company_org', label: '公司级组织', visibleByDefault: true, minWidth: 160 },
      { key: 'department', label: '一级部门', visibleByDefault: true, minWidth: 160 },
      { key: 'department_2', label: '二级部门', visibleByDefault: true, minWidth: 160 },
      { key: 'department_3', label: '三级部门', visibleByDefault: true, minWidth: 160 },
      { key: 'job_family', label: '职位族', visibleByDefault: true, minWidth: 140 },
      { key: 'job_category', label: '职位类', visibleByDefault: true, minWidth: 140 },
      { key: 'standard_position', label: '标准职位', visibleByDefault: true, minWidth: 180 },
    ],
    capabilities: { canRemind: false, canAuthorize: false, canTransfer: false, canExport: true },
  }
}
async function loadManualOpeningSetting() {
  manualOpeningSettingLoaded.value = false
  manualOpeningError.value = ''
  try {
    manualResultOpeningEnabled.value = (await performanceOtherSettingsApi.get()).manual_result_opening_enabled
    manualOpeningSettingLoaded.value = true
  } catch {
    manualOpeningError.value = '组织设置加载失败，暂时无法选择手动开通'
  }
}
async function loadTemplates() { templateLoading.value = true; templateError.value = ''; try { templates.value = cycleId.value ? await performanceProjectApi.listTemplates(cycleId.value) : [] } catch { templateError.value = '绩效模板加载失败，请稍后重试' } finally { templateLoading.value = false } }
function selectTemplate(templateId: number) { if (form.template_id === templateId) return; if (validationError.value === '请选择绩效模板') validationError.value = ''; form.template_id = templateId; form.flow_settings = { node_settings: {}, node_times: {} }; notifyCalibrators.value = false; savedNodeTimeKeys.value = new Set(); void loadTemplateWorkflow() }
async function loadTemplateWorkflow() {
  const requestedTemplateId = form.template_id
  if (!form.template_id || !cycleId.value) { workflowNodes.value = []; distributionAssessmentOptions.value = []; flowError.value = ''; openingError.value = false; return }
  flowLoading.value = true; flowError.value = ''; openingError.value = false
  try {
    const workflow = await performanceProjectApi.getTemplateWorkflow(cycleId.value, form.template_id)
    if (requestedTemplateId !== form.template_id) return
    workflowNodes.value = workflow.nodes
    distributionAssessmentOptions.value = workflow.distribution_assessment_options || []
    initializeProjectFlow(workflowNodes.value, form.flow_settings)
  } catch (error: any) {
    if (requestedTemplateId !== form.template_id) return
    workflowNodes.value = []
    distributionAssessmentOptions.value = []
    flowError.value = error?.response?.data?.detail?.message || '绩效模板流程加载失败，请稍后重试'
  } finally { if (requestedTemplateId === form.template_id) flowLoading.value = false }
}
async function loadEvaluatorOptions() { if (!cycleId.value || evaluatorOptionsLoaded.value || evaluatorOptionsLoading.value) return; evaluatorOptionsLoading.value = true; try { evaluatorOptions.value = await performanceProjectApi.listEvaluatorOptions(cycleId.value); evaluatorOptionsLoaded.value = true; notice.value = '' } catch (error: any) { notice.value = error?.response?.data?.detail || '被评估人名单加载失败，请稍后重试' } finally { evaluatorOptionsLoading.value = false } }
async function loadProject() {
  if (!projectId.value) return
  try {
    const project: ProjectSettingsResponse = await performanceProjectApi.get(projectId.value)
    basicDialogProject.value = { ...project, data_managers: project.data_managers ?? ['HRBP'] }
    form.name = project.name; form.description = project.description || ''; form.administrators = [...project.administrators]
    form.template_id = project.template_id; form.start_at = toInputTime(project.start_at); form.end_at = toInputTime(project.end_at)
    evaluatedCount.value = project.evaluated_count; projectStatus.value = project.status
    configurationCompleted.value = project.configuration_completed === true
    const savedFlow = JSON.parse(JSON.stringify(project.flow_settings || { node_settings: {}, node_times: {} }))
    savedFlow.node_settings ||= {}; savedFlow.node_times ||= {}
    form.flow_settings = { ...savedFlow, node_settings: JSON.parse(JSON.stringify(savedFlow.node_settings)), node_times: toLocalNodeTimes(savedFlow.node_times) }
    savedNodeTimeKeys.value = new Set(Object.keys(form.flow_settings.node_times))
    form.evaluator_rules = JSON.parse(JSON.stringify(project.evaluator_rules?.groups?.length ? project.evaluator_rules : { groups: [{ conditions: [{ field: '', operator: 'include', values: [] }] }] }))
    rawBaseline.value = { ...payload(), flow_settings: savedFlow }
    displayBaseline.value = JSON.parse(JSON.stringify(payload()))
    editingPolicy.value = project.editing_policy; calibrationBaseDigest.value = project.calibration_base_digest
    const hasSavedPeople = form.evaluator_rules.groups.some(group => group.conditions.some(condition => ['employee', 'directLeader', 'superior'].includes(condition.field) && condition.values.length))
      || (project.scope_rules?.groups || []).some(group => group.conditions.some(condition => condition.field === 'employee' && condition.values.length))
      || Object.values(form.flow_settings.node_settings).some(setting => setting.calibration?.phases.some(phase => phase.rules.some(rule =>
        [...(rule.subject_groups || []), ...(rule.scope_groups || [])].some(group => group.conditions.some(condition => condition.field === 'employee' && condition.values.length)),
      )))
    if (project.template_id && (hasSavedPeople || Object.values(form.flow_settings.node_settings).some(setting => Boolean((setting as any).result_reconsideration?.handler_employee_nos?.length || (setting as any).result_reconsideration?.handler)))) await loadEvaluatorOptions()
    savedView.value = true
    if (previewTimer) clearTimeout(previewTimer)
    await loadAudiencePreview()
    if (!audienceLocked.value && form.template_id && previewRulesValid()) void conflicts.check()
  } catch (error: any) { notice.value = error?.response?.data?.detail?.message || error?.response?.data?.detail || '项目加载失败' }
}
function flowSaved(project: ProjectSettingsResponse, submitted?: ProjectFlowSettings) {
  const saved = project.flow_settings || submitted
  if (!saved) return
  form.flow_settings = projectFlowWithLocalTimes(saved)
  initializeProjectFlow(workflowNodes.value, form.flow_settings)
  if (rawBaseline.value) rawBaseline.value.flow_settings = JSON.parse(JSON.stringify(saved))
  if (displayBaseline.value) displayBaseline.value.flow_settings = JSON.parse(JSON.stringify(payload().flow_settings))
  if (project.configuration_completed !== undefined) configurationCompleted.value = project.configuration_completed
  if (project.calibration_base_digest !== undefined) calibrationBaseDigest.value = project.calibration_base_digest
  if (project.editing_policy) editingPolicy.value = project.editing_policy
}
function needsResultTimeConfirmation(now = Date.now()) {
  return projectStatus.value === 'STARTED' && workflowNodes.value.some(node => {
    if (node.node_type !== 'result_view') return false
    const key = workflowNodeKey(node)
    const start = projectTimeTimestamp(form.flow_settings.node_times[key]?.start_at)
    const savedStart = projectTimeTimestamp(displayBaseline.value?.flow_settings?.node_times[key]?.start_at)
    return start < now && start !== savedStart
  })
}

async function saveDraft(finalize = false) {
  if (!projectId.value || !rawBaseline.value || !displayBaseline.value) return true
  if (flowPending.value) { validationError.value = '请先确认或取消当前流程配置'; return false }
  const current = payload()
  const patch = changedProjectSettings(rawBaseline.value, displayBaseline.value, current)
  const previousFlow = displayBaseline.value.flow_settings!
  const infoOnly = currentStep.value === 0 && patch.template_id === undefined
  if (infoOnly) delete patch.flow_settings
  if (!infoOnly && currentStep.value < 2 && calibrationHasNewPhases(previousFlow, form.flow_settings)) return true
  if (finalize && projectStatus.value !== 'STARTED' && projectStatus.value !== 'ARCHIVED') patch.configuration_completed = true
  if (!Object.keys(patch).length) return true
  if (patch.flow_settings) {
    if (calibrationHasNewPhases(previousFlow, form.flow_settings) && projectNodeTimeError(workflowNodes.value.filter(node => node.node_type === 'calibration'), form.flow_settings, Date.now(), projectStatus.value, rawBaseline.value.flow_settings)) {
      validationError.value = '请先填写新增校准阶段的完整起止时间并保存'; return false
    }
    const operations = calibrationOperations(previousFlow, form.flow_settings)
    if (operations.length) patch.calibration_operations = operations
    if (operations.some(operation => operation.operation === 'delete_phase' || operation.operation === 'delete_rule')) patch.notify_calibrators = notifyCalibrators.value
    if (calibrationBaseDigest.value) patch.calibration_base_digest = calibrationBaseDigest.value
  }
  saving.value = true
  try {
    const project: ProjectSettingsResponse | undefined = await performanceProjectApi.update(projectId.value, patch)
    if (project?.configuration_completed !== undefined) configurationCompleted.value = project.configuration_completed
    else if (patch.configuration_completed !== undefined) configurationCompleted.value = patch.configuration_completed
    rawBaseline.value = { ...rawBaseline.value, ...patch }
    displayBaseline.value = JSON.parse(JSON.stringify({ ...current, flow_settings: previousFlow }))
    if (patch.flow_settings) {
      flowSaved(project || {} as ProjectSettingsResponse, patch.flow_settings)
      notifyCalibrators.value = false
    } else if (projectSettingsEqual(current.flow_settings, previousFlow)) {
      if (project?.editing_policy) editingPolicy.value = project.editing_policy
      if (project?.calibration_base_digest !== undefined) calibrationBaseDigest.value = project.calibration_base_digest
    }
    return true
  } catch (error: any) { notice.value = error?.response?.data?.detail?.message || error?.response?.data?.detail || '当前步骤保存失败'; return false }
  finally { saving.value = false }
}
async function nextStep() {
  if (currentStep.value === 0 && !validate()) return
  if (saving.value || basicDialogSaving.value || flowSaving.value || checkingNext.value || conflicts.removing.value || resultTimeConfirmOpen.value) return
  if (currentStep.value === 0 && !audienceLocked.value) {
    checkingNext.value = true
    const clear = await conflicts.check()
    checkingNext.value = false
    if (!clear) return
  }
  if (currentStep.value === 1) {
    flowValidationSubmitted.value = true
    if (calibrationMissing()) return
    if (projectCalibrationRangeError(workflowNodes.value, form.flow_settings)) return
    validationError.value = ''
    if (flowPending.value) { validationError.value = '请先确认或取消当前流程配置'; return }
    openingError.value = workflowNodes.value.some(node => node.node_type === 'result_view'
      && !form.flow_settings.node_settings[workflowNodeKey(node)]?.result_view?.automatic_enabled
      && !form.flow_settings.node_settings[workflowNodeKey(node)]?.result_view?.manual_enabled)
    if (openingError.value) return
    if (flowLoading.value || flowError.value || !workflowNodes.value.some(node => node.node_type === 'result_view')) {
      validationError.value = flowError.value || '请先加载绩效结果查看环节'
      return
    }
  }
  if (currentStep.value < steps.length - 1) {
    if (currentStep.value === 1 && needsResultTimeConfirmation()) { currentStep.value += 1; return }
    const deferred = Boolean(displayBaseline.value && calibrationHasNewPhases(displayBaseline.value.flow_settings!, form.flow_settings))
    if (await saveDraft()) { currentStep.value += 1; if (!deferred) showSaved() }
    return
  }
  await finishTimeStep()
}
async function finishTimeStep(confirmed = false) {
  if (saving.value || (confirmed && !resultTimeConfirmOpen.value)) return
  flowValidationSubmitted.value = true
  if (calibrationMissing()) { resultTimeConfirmOpen.value = false; currentStep.value = 1; return }
  timeValidationSubmitted.value = true
  const now = Date.now()
  if (projectNodeTimeError(workflowNodes.value, form.flow_settings, now, projectStatus.value, rawBaseline.value?.flow_settings)) { resultTimeConfirmOpen.value = false; return }
  validationError.value = ''
  if (!validate()) { resultTimeConfirmOpen.value = false; return }
  if (!confirmed && needsResultTimeConfirmation(now)) { resultTimeConfirmOpen.value = true; return }
  const saved = await saveDraft(true)
  resultTimeConfirmOpen.value = false
  if (saved) { savedView.value = true; showSaved(true); leaving = true; await router.push({ name: 'PerformanceCycles' }) }
}
function confirmLeave() { if (saving.value || basicDialogSaving.value || flowSaving.value) return; leaveConfirmOpen.value = false; leaving = true; void router.push(leaveTarget) }
function warnUnsaved(event: BeforeUnloadEvent) { if (dirty.value || saving.value || basicDialogSaving.value || flowSaving.value) { event.preventDefault(); event.returnValue = '' } }
function goBack() {
  if (saving.value || basicDialogSaving.value || flowSaving.value || resultTimeConfirmOpen.value) return
  leaveTarget = { name: 'PerformanceCycles' }
  if (dirty.value) { leaveConfirmOpen.value = true; return }
  void router.push(leaveTarget)
}
onBeforeRouteLeave((to) => {
  if (saving.value || basicDialogSaving.value || flowSaving.value || resultTimeConfirmOpen.value) return false
  if (leaving || !dirty.value) return true
  leaveTarget = to
  leaveConfirmOpen.value = true
  return false
})
onMounted(async () => {
  document.body.style.overflow = 'hidden'
  window.addEventListener('beforeunload', warnUnsaved)
  await Promise.all([loadManualOpeningSetting(), loadTemplates()])
  await loadProject()
  await loadTemplateWorkflow()
  displayBaseline.value = JSON.parse(JSON.stringify(payload()))
  if (copyAudience?.groups.length && !audienceLocked.value && !basicDialogProject.value?.evaluator_rules?.groups?.length && displayBaseline.value) {
    form.evaluator_rules = JSON.parse(JSON.stringify(copyAudience))
    await loadEvaluatorOptions()
    await loadAudiencePreview()
    if (previewRulesValid()) void conflicts.check()
  }
})
onBeforeUnmount(() => { ++previewRevision; if (previewTimer) clearTimeout(previewTimer); window.removeEventListener('beforeunload', warnUnsaved); document.body.style.overflow = '' })
</script>

<style scoped>
.project-settings-page { position: fixed; inset: 0; z-index: var(--z-index-drawer); min-width: var(--performance-project-settings-min-width); box-sizing: border-box; overflow: auto; background: var(--ui-page-background); color: var(--color-text-primary); }
.project-settings-page > :deep(.full-screen-modal-header) { position: sticky; top: 0; }
.project-status-badge { padding: var(--spacing-1) var(--spacing-2); border-radius: var(--radius-sm); background: var(--color-warning-light); color: var(--color-warning); font-size: var(--font-size-md); }
.project-settings-content { width: var(--performance-form-surface-width); max-width: calc(100% - 2 * var(--performance-form-surface-page-gap)); margin: var(--performance-form-surface-page-gap) auto; box-sizing: border-box; }
.project-settings-content :deep(.settings-surface) { display: grid; gap: var(--spacing-4); padding: 0; background: transparent; box-shadow: none; }
.settings-card { width: 100%; box-sizing: border-box; padding: var(--spacing-6) var(--spacing-7); border-radius: var(--radius-lg); background: var(--color-surface-card); box-shadow: var(--performance-content-surface-shadow); }
.settings-card.flow-card, .settings-card.time-card { padding: 0; background: transparent; box-shadow: none; }
.card-heading { display: flex; align-items: center; justify-content: space-between; margin-bottom: var(--performance-input-field-gap); }
.settings-card h1, .settings-card h2 { margin: 0 0 var(--spacing-25); font-size: var(--font-size-xl); line-height: var(--performance-header-inner-height); }
.card-heading h1 { margin: 0; }
.settings-card h2 { font-size: var(--performance-page-title-size); }
.hint { margin: 0 0 var(--performance-input-field-gap); color: var(--color-text-secondary); font-size: var(--font-size-md); line-height: var(--performance-input-line-height); }
.audience-summary { margin: 0 0 var(--spacing-2); }
.audience-summary h3 { margin: 0; color: var(--color-text-primary); font: 600 var(--font-size-lg)/var(--performance-header-title-line-height) var(--font-sans); }
.audience-summary p { margin: var(--spacing-1) 0 0; color: var(--performance-settings-text-secondary); font: 400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
.audience-summary button { padding: 0; border: 0; background: transparent; color: var(--performance-button-text-color); cursor: pointer; font: inherit; }
.audience-summary button:disabled { color: var(--performance-button-link-disabled-color); cursor: default; }
.basic-grid { display: grid; grid-template-columns: 1fr 1fr; gap: var(--spacing-5) calc(2 * var(--spacing-6)); }
.basic-field { display: grid; min-width: 0; gap: var(--spacing-2); color: var(--color-text-secondary); font-size: var(--font-size-md); }
.basic-value { min-width: 0; color: var(--color-text-primary); font: 400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
.project-name { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.administrator-tags { display: flex; flex-wrap: wrap; gap: calc(var(--spacing-3) / 2); }
.administrator-tags :deep(.performance-select-shell__tag) { margin: 0; --performance-select-tag-content-max-width: 100%; }
.basic-grid input { box-sizing: border-box; width: 100%; padding: calc(var(--spacing-2) - var(--ui-control-border-width)) var(--spacing-25); border-radius: var(--control-radius); color: var(--color-text-primary); background: var(--color-surface-card); font: inherit; }
.basic-grid input:not(.ui-field-state) { border: var(--ui-control-border-width) solid var(--color-line-control); }
.required, .error { color: var(--color-danger); }
.error { margin: var(--spacing-3) 0 0; }
.flow-summary { display: grid; gap: var(--spacing-2); padding: var(--spacing-5); border: var(--ui-control-border-width) solid var(--performance-template-header-border); border-radius: var(--radius-lg); }
.flow-setting-error { display: flex; align-items: center; gap: var(--spacing-3); margin: var(--spacing-3) 0 0 calc(var(--spacing-8) + var(--spacing-3)); color: var(--color-danger); font-size: var(--font-size-md); }
.page-notice { position: fixed; right: var(--spacing-6); bottom: var(--spacing-6); padding: var(--spacing-3) var(--spacing-4); border: var(--performance-popover-border-width) solid var(--performance-template-error-border); border-radius: var(--radius-md); background: var(--performance-template-error-background); color: var(--color-text-danger-strong); }
</style>
