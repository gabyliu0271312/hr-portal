<template>
  <div class="project-flow-settings" aria-label="流程设置">
    <div v-if="loading" class="flow-state" role="status">正在加载流程设置...</div>
    <div v-else-if="error" class="flow-state flow-state--error" role="alert">{{ error }}</div>
    <div v-else-if="!nodes.length" class="flow-state">当前绩效模板暂无流程环节</div>
    <article v-for="node in nodes" v-else :key="node.node_id || `${node.node_type}-${node.order}`" class="flow-node-card">
      <header class="flow-node-header">
        <span class="flow-node-icon" aria-hidden="true"><PerformanceWorkflowStageIcon :type="node.node_type" /></span>
        <div class="flow-node-heading">
          <h2>{{ node.name }}</h2>
          <p v-if="descriptionFor(node)">{{ descriptionFor(node) }}</p>
        </div>
      </header>

      <section v-if="is360SettingsNode(node)" class="node-settings invite-settings" aria-label="360°评估人设置">
        <div class="settings-heading">
          <div><h3>360°评估人设置</h3><p>该配置对所有 360° 相关环节生效</p></div>
          <button class="outline-button" type="button" @click="openInviteDrawer(node)">设置</button>
        </div>
        <div class="invite-summary">
          <div><span>默认邀请</span><strong>{{ inviteLabel(inviteSettings(node).default_invite) }}</strong></div>
          <div><span>最少邀请人数</span><strong>{{ inviteSettings(node).minimum_invited_count }} 人</strong></div>
          <div><span>允许自愿评估</span><strong>{{ inviteSettings(node).allow_voluntary_evaluation ? '允许' : '不允许' }}</strong></div>
          <div><span>自愿评估时可查看被评估人的OKR</span><strong>{{ inviteSettings(node).allow_voluntary_evaluation && inviteSettings(node).allow_voluntary_okr_access ? '允许' : '不允许' }}</strong></div>
        </div>
      </section>

      <section v-else-if="node.node_type === 'calibration'" class="node-settings calibration-settings" aria-label="校准规则设置">
        <div class="calibration-distribution-heading">
          <strong>绩效结果强制 / 建议分布</strong>
          <PerformanceDisabledReason :disabled="Boolean(distributionReason(node))" :reason="distributionReason(node)" variant="popover">
            <UiSwitch :model-value="calibrationSettings(node).force_distribution_enabled" :disabled="Boolean(distributionReason(node))" aria-label="绩效结果强制建议分布" @update:model-value="setDistributionEnabled(node, $event)" />
          </PerformanceDisabledReason>
        </div>
        <p v-if="distributionReason(node)" class="setting-disabled-reason">{{ distributionReason(node) }}</p>
        <p class="calibration-distribution-help">开启后，可以选择一个评估项，针对评估项的等级设置强制分布和建议分布规则</p>
        <div v-if="calibrationSettings(node).force_distribution_enabled" class="distribution-settings">
          <PerformanceRadioGroup
            :model-value="distributionSettings(node).mode"
            :options="distributionModeOptions"
            :name="`distribution-mode-${nodeKey(node)}`"
            direction="horizontal"
            aria-label="分布规则配置模式"
            :disabled="Boolean(distributionReason(node))"
            @update:model-value="setDistributionMode(node, $event)"
          />
          <div v-if="distributionSettings(node).mode === 'UNIFIED'" class="distribution-rule-summary">
            <strong>分布规则</strong>
            <div v-for="(rule,index) in distributionSettings(node).rules" :key="rule.assessment_item_id" class="distribution-rule-summary__row">
              <div class="distribution-rule-card__header">
                <span>分布规则 {{ index + 1 }}</span>
                <div class="distribution-rule-card__actions">
                  <PerformanceIconButton icon="EditOutlined" :label="`编辑分布规则 ${index + 1}`" :disabled="Boolean(distributionReason(node))" @click="openDistributionEditor(node,index)" />
                  <PerformanceIconButton icon="DeleteTrashOutlined" :label="`删除分布规则 ${index + 1}`" :disabled="Boolean(distributionReason(node))" @click="removeDistributionRule(node,index)" />
                </div>
              </div>
              <div class="distribution-rule-card__meta"><span>{{ distributionAssessmentLabel(rule.assessment_item_id) }}</span><span>{{ distributionOperatorLabel(rule.min_people_operator) }} {{ rule.min_people_count }} 人</span></div>
              <span class="distribution-rule-card__label">分布规则</span>
              <div class="distribution-rule-card__conditions">
                <div v-for="(condition,conditionIndex) in rule.conditions" :key="conditionIndex" class="distribution-rule-card__condition">
                  <span>{{ distributionControlLabel(condition.control_mode) }}</span>
                  <span>{{ condition.grade_codes.map(code => distributionGradeCode(rule.assessment_item_id, code)).join('、') }}</span>
                  <span>{{ distributionOperatorLabel(condition.operator) }} {{ condition.value }} {{ distributionUnitLabel(condition.unit) }}</span>
                </div>
              </div>
              <div class="distribution-rule-card__rounding"><span class="distribution-rule-card__label">取整方式</span><span>{{ distributionRoundingLabel(rule.rounding_method) }}</span></div>
            </div>
            <PerformanceTextButton class="distribution-add-rule" label="＋ 添加分布规则" :disabled="Boolean(distributionReason(node))" @click="openDistributionEditor(node)" />
          </div>
        </div>
        <div class="settings-heading calibration-heading"><div><h3>校准规则设置 <span class="required-mark">*</span><PerformanceInfoPopover content="校准人可查看并调整其校准范围内的绩效结果" :width="320" /></h3></div></div>
        <div class="calibration-summary"><span class="info-circle">i</span><span v-if="assignmentStats[nodeKey(node)]">当前共 {{ assignmentStats[nodeKey(node)]!.evaluated_count }} 个被评估人，{{ assignmentStats[nodeKey(node)]!.assigned_count }} 人已分配校准，{{ assignmentStats[nodeKey(node)]!.unassigned_count }} 人未分配校准人。</span><span v-else>{{ assignmentError || (assignmentLoading ? '正在计算校准分配…' : '校准分配尚未计算') }}</span><PerformanceTextButton label="查看校准详情" :disabled="!projectId || !projectPayload" @click="calibrationDetailsNode = nodeKey(node)" /></div>
        <div v-for="(phase, phaseIndex) in calibrationSettings(node).phases" :key="phase.phase_id || phaseIndex" class="calibration-phase">
          <div class="phase-heading">
            <div class="phase-title">第 {{ phaseIndex + 1 }} 阶段</div>
            <PerformanceTextButton v-if="canExtendEmptyPhase(node, phaseIndex)" label="单独延期" @click="openExtension(node, phaseIndex)" />
            <PerformanceDisabledReason :disabled="Boolean(phaseDeleteReason(node, phaseIndex))" :reason="phaseDeleteReason(node, phaseIndex)" variant="popover"><PerformanceIconButton icon="DeleteTrashOutlined" :label="`删除第 ${phaseIndex + 1} 阶段`" :disabled="Boolean(phaseDeleteReason(node, phaseIndex))" @click="openDeletePhase(node, phaseIndex)" /></PerformanceDisabledReason>
          </div>
          <div class="rule-table">
            <div class="rule-table-scroll">
            <div class="rule-table-header"><span>校准人</span><span>校准范围</span><span>是否允许授权他人</span><span>操作</span></div>
            <div v-for="(rule, ruleIndex) in phase.rules" :key="ruleIndex" class="rule-row">
              <PerformanceCalibrationRuleSummary :rule="rule" subject :people-options="peopleOptions" :organization-tree="organizationTree" @open-options="emit('open-options')" />
              <PerformanceCalibrationRuleSummary :rule="rule" :people-options="peopleOptions" :organization-tree="organizationTree" @open-options="emit('open-options')" />
              <span class="rule-authorization">{{ rule.allow_authorize ? '是' : '否' }}</span>
              <span class="rule-actions"><PerformanceTextButton label="编辑" :disabled="ruleLocked(node, phaseIndex, ruleIndex)" @click="openRuleEditor(node, phaseIndex, ruleIndex)" /><PerformanceTextButton label="删除" @click="openDeleteRule(node, phaseIndex, ruleIndex)" /></span>
            </div>
            </div>
            <PerformanceTextButton class="link-button add-rule" label="＋ 添加校准规则" @click="openRuleEditor(node, phaseIndex)" />
          </div>
        </div>
        <PerformanceTextButton class="link-button add-phase" label="＋ 添加校准阶段" :disabled="flowSaving" @click="addPhase(node)" />
        <p v-if="showCalibrationError && calibrationInvalid(node)" class="calibration-range-error" role="alert">请配置校准范围</p>
        <p v-else-if="showCalibrationError && projectCalibrationRangeError([node], draft)" class="calibration-range-error" role="alert">{{ projectCalibrationRangeError([node], draft) }}</p>
      </section>

      <section v-else-if="node.node_type === 'result_view'" class="node-settings result-view-settings" aria-label="绩效结果查看设置">
        <h3>结果开通方式 <span class="required-mark">*</span></h3>
        <PerformancePromptNotice v-if="manualOpeningNoticeVisible(node)" type="warning" multiline class="result-view-notice" role="alert">
          <template #icon>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M23 12c0 6.075-4.925 11-11 11S1 18.075 1 12 5.925 1 12 1s11 4.925 11 11ZM12 7a1 1 0 0 0-1 1v5a1 1 0 1 0 2 0V8a1 1 0 0 0-1-1Zm0 8a1 1 0 1 0 0 2 1 1 0 0 0 0-2Z" fill="currentColor" /></svg>
          </template>
          本组织已不允许手动开通绩效结果，勾选「手动开通」不会生效。
        </PerformancePromptNotice>
        <div class="result-view-choices">
          <PerformanceCheckbox :model-value="resultViewSettings(node).automatic_enabled" label="按流程自动开通" :invalid="openingInvalid(node)" @update:model-value="setOpeningMode(node, 'automatic_enabled', $event)" />
          <PerformanceRadioGroup
            v-if="resultViewSettings(node).automatic_enabled"
            :model-value="resultViewSettings(node).automatic_rule"
            :name="`result-opening-${nodeKey(node)}`"
            :options="openingRuleOptions(node)"
            direction="vertical"
            gap="8px"
            aria-label="自动开通条件"
            @update:model-value="setAutomaticRule(node, $event)"
          />
          <PerformanceDisabledReason
            :disabled="manualOpeningDisabled(node)"
            :reason="manualOpeningSettingLoaded ? '组织内暂不允许手动开通绩效结果' : '正在加载组织设置，请稍后重试'"
            variant="popover"
          >
            <PerformanceCheckbox
              :model-value="resultViewSettings(node).manual_enabled"
              label="手动开通"
              :invalid="openingInvalid(node)"
              :disabled="manualOpeningDisabled(node)"
              @update:model-value="setOpeningMode(node, 'manual_enabled', $event)"
            />
          </PerformanceDisabledReason>
        </div>
        <p v-if="openingInvalid(node)" class="result-view-error" role="alert">请至少选择一种方式</p>
        <p class="setting-help">指定角色可以手动为被评估人开通绩效结果，不论被评估人的评估流程是否结束。有开通权限的角色以权限管理模块配置为准</p>
      </section>

      <section v-else-if="node.node_type === 'result_reconsideration'" class="node-settings reconsideration-settings" aria-label="结果复议处理设置">
        <h3>无法找到复议处理人时，由以下人员处理</h3>
        <PerformancePersonSelect
          :model-value="reconsiderationSettings(node).handler_employee_nos"
          :options="reconsiderationPeopleOptions"
          open-on-search
          :options-source="reconsiderationSearchResults === null ? 'local' : 'remote'"
          class="reconsideration-handler-select"
          aria-label="兜底复议处理人"
          placeholder="请选择"
          multiple
          close-on-select
          :highlight-active-option="false"
          hide-arrow
          auto-height
          tag-shape="round"
          :tag-closable="!reconsiderationLocked"
          :clearable="!reconsiderationLocked"
          :disabled="reconsiderationLocked"
          :loading="reconsiderationSearching"
          empty-text="无搜索结果"
          @search="searchReconsiderationHandlers"
          @close="resetReconsiderationSearch"
          @update:model-value="setReconsiderationHandlers(node, $event)"
        />
      </section>
    </article>
    <PerformanceCalibrationDetailScreen
      v-if="calibrationDetailsNode"
      :model-value="true"
      :project-id="projectId || null"
      :node-id="calibrationDetailsNode"
      :payload="projectPayload ? { ...projectPayload, flow_settings: projectFlowWithUtcTimes(cloneSettings(draft)) } : null"
      :stats="assignmentStats[calibrationDetailsNode] || null"
      :organizations="organizationTree"
      @update:model-value="calibrationDetailsNode = null"
    />
    <PerformanceConfirmDialog v-model="deleteOpen" :message="deletion?.ruleIndex == null ? '确定删除该校准阶段吗？' : '确定删除该校准规则吗？'" description="本次删除将在流程设置保存后生效。失去规则来源的校准任务及操作权限将被撤销，历史结果保留。" cancel-text="取消" confirm-text="删除" :error-message="deleteError" @confirm="confirmDeletion">
      <template v-if="deletion && deletesSavedCalibration(deletion)" #check><PerformanceCheckbox v-model="notifyCalibrators" label="保存时通知本次删除涉及的校准人" /></template>
    </PerformanceConfirmDialog>
    <PerformanceDialogShell v-if="extension" :model-value="true" :title="`单独延期 · 第 ${extension.phaseIndex + 1} 阶段`" :loading="extensionSaving" @close="extension = null">
      <template #description>仅保存该阶段的时间，不保存其他流程修改。</template>
      <PerformanceFormItem label="开始时间" required :invalid="Boolean(extensionErrors.start)" :error-message="extensionErrors.start" error-id="phase-extension-start-error">
        <PerformanceDateTimeField v-model="extension.start_at" input-id="phase-extension-start" aria-label="延期开始时间" time-role="start" required :disabled="extensionStartLocked || extensionSaving" :invalid="Boolean(extensionErrors.start)" :described-by="extensionErrors.start ? 'phase-extension-start-error' : ''" />
      </PerformanceFormItem>
      <PerformanceFormItem label="截止时间" required :invalid="Boolean(extensionErrors.end)" :error-message="extensionErrors.end" error-id="phase-extension-end-error">
        <PerformanceDateTimeField v-model="extension.end_at" input-id="phase-extension-end" aria-label="延期截止时间" time-role="end" required :disabled="extensionSaving" :invalid="Boolean(extensionErrors.end)" :described-by="extensionErrors.end ? 'phase-extension-end-error' : ''" />
      </PerformanceFormItem>
      <p v-if="extensionSaveError" class="phase-save-error" role="alert">{{ extensionSaveError }}</p>
      <template #footer>
        <UiButton variant="secondary" :disabled="extensionSaving" @click="extension = null">取消</UiButton>
        <UiButton variant="primary" :loading="extensionSaving" @click="saveExtension">保存延期</UiButton>
      </template>
    </PerformanceDialogShell>
    <PerformanceDistributionRuleDrawer
      v-if="distributionEditor"
      v-model="distributionDrawerOpen"
      :assessment-options="distributionAssessmentOptions"
      :used-assessment-ids="distributionUsedAssessmentIds"
      :initial-value="distributionEditor.rule"
      @confirm="saveDistributionRule"
      @cancel="distributionEditor = null"
    />
    <PerformanceProject360InviteSettingsDrawer
      v-if="inviteDrawerNode"
      v-model="inviteDrawerOpen"
      :settings="inviteSettings(inviteDrawerNode)"
      :employee-type-options="employeeTypeOptions"
      :project-id="projectId"
      :project-status="projectStatus"
      :saving="inviteSaving"
      :save-error="inviteSaveError"
      @open-options="emit('open-options')"
      @confirm="saveInviteSettings"
    />
    <PerformanceCalibrationRuleDrawer
      v-if="ruleEditor"
      v-model="drawerOpen"
      :mode="ruleEditor.ruleIndex === null ? 'create' : 'edit'"
      :rule="ruleEditor.rule"
      :project-id="projectId"
      :project-payload="projectPayload ? { ...projectPayload, flow_settings: projectFlowWithUtcTimes(cloneSettings(draft)) } : null"
      :people-options="peopleOptions"
      :organization-tree="organizationTree"
      :hire-date-range="hireDateRange"
      :assessment-options="distributionAssessmentOptions"
      :position-level-options="positionLevelOptions"
      :distribution-mode="distributionReason(ruleEditor.node) ? 'UNIFIED' : distributionSettings(ruleEditor.node).mode"
      @open-options="emit('open-options')"
      @confirm="saveRuleEditor"
      @cancel="ruleEditor = null"
    />
  </div>
</template>

<script setup lang="ts">
import PerformanceCalibrationRuleSummary from './PerformanceCalibrationRuleSummary.vue'
import PerformanceCalibrationDetailScreen from './PerformanceCalibrationDetailScreen.vue'
import type { PerformanceSearchSelectOption } from './PerformanceSearchSelect.vue'
import PerformancePersonSelect from './PerformancePersonSelect.vue'
import { projectCalibrationRangeError, createCalibrationPhaseId, createCalibrationRuleId, calibrationPhaseKey, ensureCalibrationPhaseIds, syncCalibrationPhaseTimes, initializeProjectFlow, projectFlowWithLocalTimes, projectFlowWithUtcTimes, mergeProjectDisplayChanges, calibrationSavedTimestamp, projectStartLocked, projectTimeFieldErrors, projectTimeTimestamp, type ProjectEditingPolicy, type ProjectSettingsResponse, type ProjectSettingsPatch } from './performanceProjectCalibration'
import PerformanceConfirmDialog from './PerformanceConfirmDialog.vue'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformanceDateTimeField from './PerformanceDateTimeField.vue'
import PerformanceFormItem from './PerformanceFormItem.vue'
import UiButton from '@/components/ui/UiButton.vue'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { PerformanceCalibrationAssignment, PerformanceDistributionAssessmentOption, PerformanceDistributionMode, PerformanceDistributionRule, PerformanceDistributionRounding, PerformanceHrbpOrganizationNode, PerformanceProjectFlowRule, PerformanceProjectFlowSettings, PerformanceProjectPayload, PerformanceWorkflowNode } from '@/api/performance'
import { performanceProjectApi } from '@/api/performance'
import PerformanceCheckbox from '@/components/performance/PerformanceCheckbox.vue'
import PerformanceDisabledReason from '@/components/performance/PerformanceDisabledReason.vue'
import PerformanceDistributionRuleDrawer from '@/components/performance/PerformanceDistributionRuleDrawer.vue'
import PerformanceInfoPopover from '@/components/performance/PerformanceInfoPopover.vue'
import PerformanceRadioGroup from '@/components/performance/PerformanceRadioGroup.vue'
import PerformanceIconButton from '@/components/performance/PerformanceIconButton.vue'
import PerformanceTextButton from '@/components/performance/PerformanceTextButton.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import PerformanceCalibrationRuleDrawer from '@/components/performance/PerformanceCalibrationRuleDrawer.vue'
import PerformanceProject360InviteSettingsDrawer from '@/components/performance/PerformanceProject360InviteSettingsDrawer.vue'
import PerformancePromptNotice from '@/components/performance/PerformancePromptNotice.vue'
import { isReviewer360Node } from '@/components/performance/performanceExecutorOptions'
import PerformanceWorkflowStageIcon from '@/views/performance/PerformanceWorkflowStageIcon.vue'

type PeopleOption = { value: string; label: string }
type RuleEditorState = {
  open: boolean
  node: PerformanceWorkflowNode
  phaseIndex: number
  ruleIndex: number | null
  rule: PerformanceProjectFlowRule | null
}

const props = withDefaults(defineProps<{
  nodes: PerformanceWorkflowNode[]
  modelValue?: PerformanceProjectFlowSettings
  peopleOptions?: PeopleOption[]
  employeeTypeOptions?: Array<{ value: string; label: string }>
  organizationTree?: PerformanceHrbpOrganizationNode[]
  hireDateRange?: { min: string | null; max: string | null }
  evaluatedCount?: number
  projectId?: number | null
  cycleId?: number | null
  projectPayload?: PerformanceProjectPayload | null
  savedFlowSettings?: PerformanceProjectFlowSettings
  baselineFlowSettings?: PerformanceProjectFlowSettings
  projectStatus?: string
  editingPolicy?: ProjectEditingPolicy
  calibrationBaseDigest?: string
  loading?: boolean
  error?: string
  manualResultOpeningEnabled?: boolean
  manualOpeningSettingLoaded?: boolean
  distributionAssessmentOptions?: PerformanceDistributionAssessmentOption[]
  positionLevelOptions?: Array<{ value: string; label: string }>
  showOpeningError?: boolean
  showCalibrationError?: boolean
  notifyOnSave?: boolean
}>(), { modelValue: () => ({ node_settings: {}, node_times: {} }), peopleOptions: () => [], organizationTree: () => [], distributionAssessmentOptions: () => [], positionLevelOptions: () => [], evaluatedCount: 0, loading: false, error: '', showOpeningError: false, manualResultOpeningEnabled: true, manualOpeningSettingLoaded: true })
const emit = defineEmits<{ 'update:modelValue': [value: PerformanceProjectFlowSettings]; 'update:notifyOnSave': [value: boolean]; 'open-options': []; saved: [project: ProjectSettingsResponse, submitted?: PerformanceProjectFlowSettings]; 'pending-change': [value: boolean]; 'saving-change': [value: boolean] }>()
const savedFlow = ref(cloneSettings(props.savedFlowSettings || props.modelValue))
const baselineFlow = ref(props.baselineFlowSettings ? projectFlowWithLocalTimes(props.baselineFlowSettings) : cloneSettings(props.modelValue))
initializeProjectFlow(props.nodes, baselineFlow.value)
const savedPolicy = ref(props.editingPolicy)
const baseDigest = ref(props.calibrationBaseDigest)
const serverClockOffset = ref(props.editingPolicy ? Date.parse(props.editingPolicy.server_now) - Date.now() : 0)
const clock = ref(Date.now())
const clockTimer = setInterval(() => { clock.value = Date.now() }, 1000)
type CalibrationDeletion = { node: PerformanceWorkflowNode; phaseIndex: number; ruleIndex?: number }
const deletion = ref<CalibrationDeletion | null>(null)
const deleteError = ref('')
const notifyCalibrators = ref(false)
const deleteOpen = computed({ get: () => Boolean(deletion.value), set: value => { if (!value) deletion.value = null } })
const extension = ref<{ node: PerformanceWorkflowNode; phaseId: string; phaseIndex: number; start_at: string; end_at: string } | null>(null)
const extensionSaving = ref(false)
const extensionSubmitted = ref(false)
const extensionSaveError = ref('')
const extensionErrors = computed(() => extensionSubmitted.value ? extensionTimeErrors() : { start: '', end: '' })
const extensionStartLocked = computed(() => Boolean(extension.value && projectStartLocked(props.projectStatus || 'DRAFT', undefined, clock.value + serverClockOffset.value, savedFlow.value, nodeKey(extension.value.node), extension.value.phaseId)))
const draft = ref<PerformanceProjectFlowSettings>(cloneSettings(props.modelValue))
const lastEmitted = ref(JSON.stringify(draft.value))
const ruleEditor = ref<RuleEditorState | null>(null)
const drawerOpen = computed({ get: () => Boolean(ruleEditor.value), set: value => { if (!value) ruleEditor.value = null } })
const inviteDrawerNode = ref<PerformanceWorkflowNode | null>(null)
const distributionEditor = ref<{ node: PerformanceWorkflowNode; ruleIndex: number | null; rule: PerformanceDistributionRule | null } | null>(null)
const distributionDrawerOpen = computed({ get: () => Boolean(distributionEditor.value), set: value => { if (!value) distributionEditor.value = null } })
const distributionModeOptions = [
  { value: 'UNIFIED', label: '统一配置规则' },
  { value: 'BY_CALIBRATION_SCOPE', label: '按校准范围配置规则', description: '按校准范围分别配置分布规则' },
]
const distributionAssessmentOptions = computed(() => props.distributionAssessmentOptions)
const distributionUsedAssessmentIds = computed(() => distributionEditor.value ? distributionSettings(distributionEditor.value.node).rules.map(rule => rule.assessment_item_id) : [])
const inviteSaving = ref(false)
const flowSaving = computed(() => inviteSaving.value || extensionSaving.value)
const inviteSaveError = ref('')
const inviteDrawerOpen = computed({ get: () => Boolean(inviteDrawerNode.value), set: value => { if (!value) inviteDrawerNode.value = null } })
const REVIEWER_360_SETTINGS_HINT = '「360°评估人设置」在首个 360° 环节设置，对所有 360° 环节生效'
const descriptions: Record<string, string> = {
  calibration: '校准人可按校准范围查看和修改最终绩效结果（不受汇报线限制）',
}
const first360NodeKey = computed(() => {
  const node = props.nodes.find(isReviewer360Node)
  return node ? nodeKey(node) : null
})
const peopleOptions = computed(() => props.peopleOptions)
const reconsiderationLocked = computed(() => Boolean(props.projectStatus && props.projectStatus !== 'DRAFT'))
const reconsiderationSearching = ref(false)
const reconsiderationSearchResults = ref<PerformanceSearchSelectOption[] | null>(null)
const reconsiderationSelectedPeople = ref(new Map<string, PerformanceSearchSelectOption>())
let reconsiderationSearchVersion = 0
const reconsiderationPeopleOptions = computed(() => {
  if (reconsiderationSearchResults.value !== null) return reconsiderationSearchResults.value
  const selected = new Set(props.nodes.flatMap(node => draft.value.node_settings[nodeKey(node)]?.result_reconsideration?.handler_employee_nos || []))
  const options = [...props.peopleOptions, ...reconsiderationSelectedPeople.value.values()].filter(option => selected.has(option.value)).map(option => ({ ...option, showAvatar: true }))
  return Array.from(new Map(options.map(option => [option.value, option])).values())
})

function resetReconsiderationSearch() {
  reconsiderationSearchVersion++
  reconsiderationSearching.value = false
  reconsiderationSearchResults.value = null
}
watch(() => [props.cycleId, props.projectId, reconsiderationLocked.value], resetReconsiderationSearch)
async function searchReconsiderationHandlers(keyword: string) {
  resetReconsiderationSearch()
  const query = keyword.trim()
  if (!query || !props.cycleId || reconsiderationLocked.value) return
  const version = reconsiderationSearchVersion
  reconsiderationSearchResults.value = []
  reconsiderationSearching.value = true
  try {
    const people = await performanceProjectApi.searchEvaluatorPeople(props.cycleId, query, props.projectId)
    if (version !== reconsiderationSearchVersion) return
    reconsiderationSearchResults.value = people.map(person => ({
      value: person.value,
      label: person.label,
      showAvatar: true, avatar_url: person.avatar_url, avatar_fallback_text: person.avatar_fallback_text,
      subLabel: person.sub_label ?? undefined,
    }))
  } catch {
    if (version === reconsiderationSearchVersion) reconsiderationSearchResults.value = []
  } finally {
    if (version === reconsiderationSearchVersion) reconsiderationSearching.value = false
  }
}

function is360SettingsNode(node: PerformanceWorkflowNode) { return first360NodeKey.value !== null && nodeKey(node) === first360NodeKey.value }
function cloneSettings(value?: PerformanceProjectFlowSettings): PerformanceProjectFlowSettings {
  return JSON.parse(JSON.stringify(value || { node_settings: {}, node_times: {} }))
}
function nodeKey(node: PerformanceWorkflowNode) { return node.node_id || `${node.node_type}-${node.order}` }
function savedPhases(node: PerformanceWorkflowNode) { return baselineFlow.value.node_settings[nodeKey(node)]?.calibration?.phases || [] }
function existingPhase(node: PerformanceWorkflowNode, index: number) {
  const phase = calibrationSettings(node).phases[index]
  return phase && savedPhases(node).some((item, oldIndex) => calibrationPhaseKey(item, oldIndex) === calibrationPhaseKey(phase, index))
}
function existingRule(node: PerformanceWorkflowNode, phaseIndex: number, ruleIndex: number) {
  if (!existingPhase(node, phaseIndex)) return false
  const rule = calibrationSettings(node).phases[phaseIndex].rules[ruleIndex] as PerformanceProjectFlowRule & { rule_id?: string }
  const oldPhase = savedPhases(node).find((phase, index) => calibrationPhaseKey(phase, index) === calibrationPhaseKey(calibrationSettings(node).phases[phaseIndex], phaseIndex))
  return rule.rule_id ? oldPhase?.rules.some(item => (item as typeof rule).rule_id === rule.rule_id) : Boolean(oldPhase?.rules[ruleIndex])
}
function ruleLocked(node: PerformanceWorkflowNode, phaseIndex: number, ruleIndex: number) {
  return existingRule(node, phaseIndex, ruleIndex) && !(savedPolicy.value?.calibration_nodes[nodeKey(node)]?.can_edit_rule_content ?? props.projectStatus !== 'STARTED')
}
function distributionReason(node: PerformanceWorkflowNode) {
  const policy = savedPolicy.value?.calibration_nodes[nodeKey(node)]
  if (policy?.can_edit_distribution === false) return policy.distribution_disabled_reason || '校准阶段已开始，无法修改分布规则'
  const phases = savedPhases(node)
  const time = savedFlow.value.node_times[nodeKey(node)]
  const now = clock.value + serverClockOffset.value
  if (phases.some((phase, index) => {
    const start = time?.phase_times?.[calibrationPhaseKey(phase, index)]?.start_at || (index === 0 ? time?.start_at : undefined)
    const timestamp = calibrationSavedTimestamp(start)
    return Number.isFinite(timestamp) ? now >= timestamp : props.projectStatus === 'STARTED'
  })) return '校准阶段已开始，无法修改分布规则'
  return ''
}
function phaseDeleteReason(node: PerformanceWorkflowNode, index: number) {
  if (calibrationSettings(node).phases.length <= 1) return '至少保留一个校准阶段'
  if (props.projectStatus !== 'STARTED') return ''
  if (!existingPhase(node, index) || !props.projectId && !props.editingPolicy) return ''
  const phaseId = calibrationPhaseKey(calibrationSettings(node).phases[index], index)
  const policy = savedPolicy.value?.calibration_nodes[nodeKey(node)]?.phases[phaseId]
  if (policy?.can_delete === false) return policy.delete_disabled_reason || '阶段已截止，请先延期并保存后再删除'
  const time = savedFlow.value.node_times[nodeKey(node)]
  const oldIndex = savedPhases(node).findIndex((phase, i) => calibrationPhaseKey(phase, i) === phaseId)
  const end = time?.phase_times?.[phaseId]?.end_at || (oldIndex === 0 ? time?.end_at : undefined)
  const timestamp = calibrationSavedTimestamp(end)
  return Number.isFinite(timestamp) && clock.value + serverClockOffset.value >= timestamp ? '阶段已截止，请先延期并保存后再删除' : ''
}
function setDistributionEnabled(node: PerformanceWorkflowNode, value: boolean) { if (!distributionReason(node)) calibrationSettings(node).force_distribution_enabled = value }
function settingsForSave(settings: PerformanceProjectFlowSettings) {
  return cloneSettings(mergeProjectDisplayChanges(savedFlow.value, projectFlowWithUtcTimes(baselineFlow.value), projectFlowWithUtcTimes(settings)))
}
function acceptSaved(project: ProjectSettingsResponse, submitted: PerformanceProjectFlowSettings, settings: PerformanceProjectFlowSettings, remainingDraft: PerformanceProjectFlowSettings) {
  savedFlow.value = cloneSettings(project.flow_settings || submitted)
  draft.value = projectFlowWithLocalTimes(savedFlow.value)
  ensureAllNodes()
  baselineFlow.value = cloneSettings(draft.value)
  draft.value = cloneSettings(mergeProjectDisplayChanges(baselineFlow.value, settings, remainingDraft))
  ensureAllNodes()
  lastEmitted.value = JSON.stringify(draft.value)
  if (project.calibration_base_digest !== undefined) baseDigest.value = project.calibration_base_digest
  if (project.editing_policy) { savedPolicy.value = project.editing_policy; serverClockOffset.value = Date.parse(project.editing_policy.server_now) - Date.now() }
  emit('saved', { ...project, flow_settings: cloneSettings(savedFlow.value) }, submitted)
  emit('update:modelValue', cloneSettings(draft.value))
}
async function persistScopedFlow(submitted: PerformanceProjectFlowSettings, settings: PerformanceProjectFlowSettings, remainingDraft: PerformanceProjectFlowSettings) {
  const patch: ProjectSettingsPatch = { flow_settings: submitted }
  if (baseDigest.value) patch.calibration_base_digest = baseDigest.value
  const project = await performanceProjectApi.update(props.projectId!, patch) as ProjectSettingsResponse
  acceptSaved(project, submitted, settings, remainingDraft)
}
function canExtendEmptyPhase(node: PerformanceWorkflowNode, phaseIndex: number) {
  const current = calibrationSettings(node).phases
  if (!props.projectId || props.projectStatus !== 'STARTED' || current.length < 2 || !phaseDeleteReason(node, phaseIndex)) return false
  const phaseId = calibrationPhaseKey(current[phaseIndex], phaseIndex)
  const phases = savedPhases(node)
  return phases.length > 1 && phases.some((phase, index) => calibrationPhaseKey(phase, index) === phaseId && !phase.rules?.length)
}
function openExtension(node: PerformanceWorkflowNode, phaseIndex: number) {
  if (flowSaving.value || !canExtendEmptyPhase(node, phaseIndex)) return
  const phaseId = calibrationPhaseKey(calibrationSettings(node).phases[phaseIndex], phaseIndex)
  const saved = baselineFlow.value.node_times[nodeKey(node)]?.phase_times?.[phaseId]
  extensionSubmitted.value = false
  extensionSaveError.value = ''
  extension.value = { node, phaseId, phaseIndex, start_at: saved?.start_at || '', end_at: saved?.end_at || '' }
}
function applyExtension(settings: PerformanceProjectFlowSettings, target: NonNullable<typeof extension.value>) {
  const time = settings.node_times[nodeKey(target.node)]
  if (!time) return
  const ranges = time.phase_times ||= {}
  ranges[target.phaseId] = { start_at: target.start_at, end_at: target.end_at }
  syncCalibrationPhaseTimes(settings.node_settings, settings.node_times)
}
function extensionTimeErrors(now = clock.value + serverClockOffset.value) {
  const target = extension.value
  if (!target) return { start: '', end: '' }
  const settings = cloneSettings(baselineFlow.value)
  applyExtension(settings, target)
  const errors = projectTimeFieldErrors(props.nodes, settings, target.node, now, props.projectStatus, savedFlow.value, true, target.phaseId)
  if (!errors.end && projectTimeTimestamp(target.end_at) <= now) errors.end = '延期后的截止时间必须晚于当前时间'
  return errors
}
async function saveExtension() {
  const target = extension.value
  if (!target || flowSaving.value) return
  extensionSubmitted.value = true
  const errors = extensionTimeErrors(Date.now() + serverClockOffset.value)
  if (errors.start || errors.end) return
  const key = nodeKey(target.node)
  const settings = cloneSettings(baselineFlow.value)
  applyExtension(settings, target)
  const submitted = settingsForSave(settings)
  if (!savedFlow.value.node_times[key]?.phase_times) {
    submitted.node_times[key] = { ...submitted.node_times[key], ...projectFlowWithUtcTimes(settings).node_times[key] }
  }
  const remainingDraft = cloneSettings(draft.value)
  applyExtension(remainingDraft, target)
  extensionSaving.value = true
  extensionSaveError.value = ''
  try {
    await persistScopedFlow(submitted, settings, remainingDraft)
    extension.value = null
  } catch (error: any) {
    extensionSaveError.value = error?.response?.data?.detail?.message || error?.response?.data?.detail || '延期保存失败，请重试'
  } finally { extensionSaving.value = false }
}
function defaultFor(node: PerformanceWorkflowNode) {
  if (is360SettingsNode(node)) return { invite: { default_invite: 'DIRECT_SUBORDINATES' as const, minimum_invited_count: 5, exclude_default_invite_from_limit: true, recommended_invite: [], allow_voluntary_evaluation: false, allow_voluntary_okr_access: false } }
  if (node.node_type === 'calibration') return { calibration: { force_distribution_enabled: false, distribution: { mode: 'UNIFIED' as const, rules: [], scope_configured: false }, phases: [{ rules: [] }] } }
  if (node.node_type === 'result_view') return { result_view: { automatic_enabled: false, manual_enabled: false, automatic_rule: 'PREVIOUS_AND_START' as const } }
  if (node.node_type === 'result_reconsideration') return { result_reconsideration: { handler_employee_nos: [] } }
  return {}
}
function ensureNode(node: PerformanceWorkflowNode) {
  const key = nodeKey(node)
  const defaults = defaultFor(node) as typeof draft.value.node_settings[string]
  if (!draft.value.node_settings[key]) draft.value.node_settings[key] = defaults
  const settings = draft.value.node_settings[key]
  if (is360SettingsNode(node)) {
    settings.invite ||= defaults.invite
    settings.invite!.allow_voluntary_okr_access ??= false
  }
  if (node.node_type === 'result_view' && !settings.result_view) settings.result_view = defaults.result_view
  if (node.node_type === 'result_reconsideration') {
    if (!settings.result_reconsideration) settings.result_reconsideration = defaults.result_reconsideration
    const reconsideration = settings.result_reconsideration as { handler_employee_nos?: unknown; handler?: unknown }
    if (!Array.isArray(reconsideration.handler_employee_nos)) {
      const legacy = typeof reconsideration.handler === 'string' && reconsideration.handler.trim() ? [reconsideration.handler.trim()] : []
      reconsideration.handler_employee_nos = legacy
    }
    delete reconsideration.handler
  }
  if (node.node_type === 'calibration') {
    const calibration = settings.calibration || defaults.calibration!
    if (!settings.calibration) settings.calibration = calibration
    calibration.distribution ||= { mode: 'UNIFIED', rules: [], scope_configured: false }
    calibration.phases ??= defaults.calibration!.phases
    calibration.phases.forEach(phase => { phase.rules ??= [] })
  }
}
function ensureAllNodes() { props.nodes.forEach(ensureNode); ensureCalibrationPhaseIds(draft.value.node_settings); syncCalibrationPhaseTimes(draft.value.node_settings, draft.value.node_times) }
function inviteSettings(node: PerformanceWorkflowNode) { ensureNode(node); return draft.value.node_settings[nodeKey(node)].invite! }
function calibrationSettings(node: PerformanceWorkflowNode) { ensureNode(node); return draft.value.node_settings[nodeKey(node)].calibration! }
function distributionSettings(node: PerformanceWorkflowNode) { const calibration = calibrationSettings(node); return calibration.distribution ||= { mode: 'UNIFIED', rules: [], scope_configured: false } }
function setDistributionMode(node: PerformanceWorkflowNode, value: string) { if (!distributionReason(node)) distributionSettings(node).mode = value as PerformanceDistributionMode }
function openDistributionEditor(node: PerformanceWorkflowNode, ruleIndex: number | null = null) {
  if (distributionReason(node)) return
  const rule = ruleIndex === null ? null : distributionSettings(node).rules[ruleIndex]
  distributionEditor.value = { node, ruleIndex, rule: rule ? JSON.parse(JSON.stringify(rule)) : null }
}
function saveDistributionRule(rule: PerformanceDistributionRule) {
  const editor = distributionEditor.value
  if (!editor || distributionReason(editor.node)) return
  const rules = distributionSettings(editor.node).rules
  if (editor.ruleIndex === null) rules.push(rule)
  else rules.splice(editor.ruleIndex, 1, rule)
  distributionEditor.value = null
}
function removeDistributionRule(node: PerformanceWorkflowNode, index: number) { if (!distributionReason(node)) distributionSettings(node).rules.splice(index, 1) }
function distributionAssessmentOption(id: string) { return props.distributionAssessmentOptions.find(option => option.id === id) }
function distributionAssessmentLabel(id: string) { return distributionAssessmentOption(id)?.label || id }
function distributionGradeCode(assessmentId: string, value: string) {
  const grade = distributionAssessmentOption(assessmentId)?.grade_options.find(option => option.value === value || option.legacy_value === value)
  return grade?.value || value
}
function distributionControlLabel(value: string) { return value === 'HARD' ? '强制' : '建议' }
function distributionOperatorLabel(value?: string) { return { EQ: '等于', LT: '小于', LTE: '小于等于', GT: '大于', GTE: '大于等于' }[value || 'GTE'] }
function distributionUnitLabel(value: string) { return value === 'PERCENT' ? '%' : '人' }
function distributionRoundingLabel(value: PerformanceDistributionRounding) { return { ROUND: '四舍五入', CEIL: '向上取整', FLOOR: '向下取整', NONE: '不强制取整' }[value] }
function resultViewSettings(node: PerformanceWorkflowNode) { ensureNode(node); return draft.value.node_settings[nodeKey(node)].result_view! }
function reconsiderationSettings(node: PerformanceWorkflowNode) { ensureNode(node); return draft.value.node_settings[nodeKey(node)].result_reconsideration! }
function descriptionFor(node: PerformanceWorkflowNode) { return node.description || (is360SettingsNode(node) ? REVIEWER_360_SETTINGS_HINT : descriptions[node.node_type] || '') }
function inviteLabel(value: string) { return value === 'DIRECT_SUBORDINATES' ? '直属下级' : '暂未配置' }
function openInviteDrawer(node: PerformanceWorkflowNode) {
  if (flowSaving.value) return
  inviteSaveError.value = ''; inviteDrawerNode.value = node
}
async function saveInviteSettings(value: NonNullable<PerformanceProjectFlowSettings['node_settings'][string]['invite']>) {
  if (!inviteDrawerNode.value || flowSaving.value) return
  const key = nodeKey(inviteDrawerNode.value)
  inviteSaveError.value = ''
  const remainingDraft = cloneSettings(draft.value)
  remainingDraft.node_settings[key] = { ...remainingDraft.node_settings[key], invite: value }
  if (props.projectId && props.projectPayload) {
    const settings = cloneSettings(baselineFlow.value)
    settings.node_settings[key] = { ...settings.node_settings[key], invite: value }
    const submitted = settingsForSave(settings)
    const inviteNode = submitted.node_settings[key]
    if (inviteNode?.invite) {
      if (!savedFlow.value.node_settings[key]?.invite) inviteNode.invite = { ...value, ...inviteNode.invite }
      inviteNode.invite.allow_voluntary_okr_access ??= false
    }
    inviteSaving.value = true
    try {
      await persistScopedFlow(submitted, settings, remainingDraft)
    } catch (error: any) {
      inviteSaveError.value = error?.response?.data?.detail || '360°评估人设置保存失败'
      return
    } finally { inviteSaving.value = false }
  } else draft.value = remainingDraft
  inviteDrawerNode.value = null
}
function openRuleEditor(node: PerformanceWorkflowNode, phaseIndex: number, ruleIndex: number | null = null) {
  if (flowSaving.value || ruleIndex !== null && ruleLocked(node, phaseIndex, ruleIndex)) return
  const rule = ruleIndex === null ? null : calibrationSettings(node).phases[phaseIndex].rules[ruleIndex]
  ruleEditor.value = { open: true, node, phaseIndex, ruleIndex, rule: rule ? JSON.parse(JSON.stringify(rule)) : null }
}
function saveRuleEditor(rule: PerformanceProjectFlowRule) {
  const editor = ruleEditor.value
  if (!editor || flowSaving.value || editor.ruleIndex !== null && ruleLocked(editor.node, editor.phaseIndex, editor.ruleIndex)) return
  const rules = calibrationSettings(editor.node).phases[editor.phaseIndex]?.rules
  if (!rules) return
  const next = { ...rule, ...(distributionReason(editor.node) ? { distribution_rules: editor.ruleIndex === null ? [] : rules[editor.ruleIndex].distribution_rules } : {}), rule_id: editor.ruleIndex === null ? createCalibrationRuleId() : rules[editor.ruleIndex].rule_id }
  if (editor.ruleIndex === null) rules.push(next)
  else rules.splice(editor.ruleIndex, 1, next)
  ruleEditor.value = null
}
function setInviteDefault(node: PerformanceWorkflowNode, event: Event) { inviteSettings(node).default_invite = (event.target as HTMLSelectElement).value as 'DIRECT_SUBORDINATES' | 'NONE' }
function setMinimumInviteCount(node: PerformanceWorkflowNode, event: Event) { inviteSettings(node).minimum_invited_count = Number((event.target as HTMLInputElement).value) }
function calibrationInvalid(node: PerformanceWorkflowNode) {
  const phases = calibrationSettings(node).phases
  return !phases.length || phases.some(phase => !phase.rules.length)
}
function deletesSavedCalibration({ node, phaseIndex, ruleIndex }: CalibrationDeletion) {
  return ruleIndex === undefined ? existingPhase(node, phaseIndex) : existingRule(node, phaseIndex, ruleIndex)
}
function openDeleteRule(node: PerformanceWorkflowNode, phaseIndex: number, ruleIndex: number) {
  if (flowSaving.value) return
  deleteError.value = ''; notifyCalibrators.value = Boolean(props.notifyOnSave); deletion.value = { node, phaseIndex, ruleIndex }
}
function openDeletePhase(node: PerformanceWorkflowNode, phaseIndex: number) {
  if (flowSaving.value || phaseDeleteReason(node, phaseIndex)) return
  deleteError.value = ''; notifyCalibrators.value = Boolean(props.notifyOnSave); deletion.value = { node, phaseIndex }
}
function confirmDeletion() {
  const target = deletion.value
  if (!target || flowSaving.value) return
  const { node, phaseIndex, ruleIndex } = target
  const reason = ruleIndex === undefined ? phaseDeleteReason(node, phaseIndex) : ''
  if (reason) { deleteError.value = reason; return }
  if (deletesSavedCalibration(target)) emit('update:notifyOnSave', notifyCalibrators.value)
  const phases = calibrationSettings(node).phases
  if (ruleIndex === undefined) phases.splice(phaseIndex, 1)
  else phases[phaseIndex].rules.splice(ruleIndex, 1)
  syncCalibrationPhaseTimes(draft.value.node_settings, draft.value.node_times)
  deletion.value = null
}
function addPhase(node: PerformanceWorkflowNode) {
  if (flowSaving.value) return
  calibrationSettings(node).phases.push({ phase_id: createCalibrationPhaseId(), rules: [] })
}
function setReconsiderationHandlers(node: PerformanceWorkflowNode, value: string | string[] | null) {
  if (reconsiderationLocked.value) return
  const values = Array.isArray(value) ? value : value ? [value] : []
  for (const option of reconsiderationSearchResults.value ?? []) {
    if (values.includes(option.value)) reconsiderationSelectedPeople.value.set(option.value, option)
  }
  reconsiderationSettings(node).handler_employee_nos = [...new Set(values.filter(Boolean))]
}
function openingInvalid(node: PerformanceWorkflowNode) { const view = resultViewSettings(node); return props.showOpeningError && !view.automatic_enabled && !view.manual_enabled }
function manualOpeningNoticeVisible(node: PerformanceWorkflowNode) {
  return node.node_type === 'result_view' && !props.manualResultOpeningEnabled && resultViewSettings(node).manual_enabled
}
function manualOpeningDisabled(node: PerformanceWorkflowNode) {
  if (node.node_type !== 'result_view') return false
  const manualEnabled = resultViewSettings(node).manual_enabled
  if (props.projectId && manualEnabled) return false
  return !props.manualOpeningSettingLoaded || !props.manualResultOpeningEnabled
}
function openingRuleOptions(node: PerformanceWorkflowNode) {
  const previousIndex = props.nodes.findIndex(item => nodeKey(item) === nodeKey(node)) - 1
  const previousName = previousIndex >= 0 ? props.nodes[previousIndex].name : '项目启动'
  return [
    { value: 'PREVIOUS_AND_START', label: `完成${previousName}，且到达${node.name}开始时间时开通` },
    { value: 'PREVIOUS_IMMEDIATE', label: `完成${previousName}，立即开通` },
  ]
}
function setOpeningMode(node: PerformanceWorkflowNode, field: 'automatic_enabled' | 'manual_enabled', enabled: boolean) {
  if (field === 'manual_enabled' && enabled && manualOpeningDisabled(node)) return
  resultViewSettings(node)[field] = enabled
}
function setAutomaticRule(node: PerformanceWorkflowNode, value: string) { resultViewSettings(node).automatic_rule = value as 'PREVIOUS_AND_START' | 'PREVIOUS_IMMEDIATE' }
const calibrationDetailsNode = ref<string | null>(null)
const assignmentStats = ref<Record<string, PerformanceCalibrationAssignment | null>>({})
const assignmentLoading = ref(false)
const assignmentError = ref('')
let assignmentRequest = 0
let assignmentTimer: ReturnType<typeof setTimeout> | undefined
watch(() => JSON.stringify({ projectId: props.projectId, payload: props.projectPayload, settings: draft.value }), () => {
  const request = ++assignmentRequest
  clearTimeout(assignmentTimer)
  assignmentStats.value = {}
  assignmentError.value = ''
  assignmentLoading.value = false
  if (!props.projectId || !props.projectPayload || !props.nodes.some(node => node.node_type === 'calibration')) return
  assignmentLoading.value = true
  assignmentTimer = setTimeout(async () => {
    try {
      const stats = await performanceProjectApi.calibrationPreview(props.projectId!, { ...props.projectPayload!, flow_settings: cloneSettings(draft.value) })
      if (request === assignmentRequest) assignmentStats.value = stats
    } catch {
      if (request === assignmentRequest) assignmentError.value = '校准分配计算失败，请检查规则或重新加载项目'
    } finally {
      if (request === assignmentRequest) assignmentLoading.value = false
    }
  }, 150)
}, { immediate: true })
onBeforeUnmount(() => { assignmentRequest++; resetReconsiderationSearch(); clearTimeout(assignmentTimer); clearInterval(clockTimer) })
watch(() => props.savedFlowSettings, value => { if (value) savedFlow.value = cloneSettings(value) }, { deep: true })
watch(() => props.baselineFlowSettings, value => { if (value) { baselineFlow.value = projectFlowWithLocalTimes(value); initializeProjectFlow(props.nodes, baselineFlow.value) } }, { deep: true })
watch(() => props.editingPolicy, value => { savedPolicy.value = value; if (value) serverClockOffset.value = Date.parse(value.server_now) - Date.now() })
watch(() => props.calibrationBaseDigest, value => { baseDigest.value = value })
watch(flowSaving, value => emit('saving-change', value), { immediate: true })
watch(() => Boolean(ruleEditor.value || deletion.value || extension.value || inviteDrawerNode.value || distributionEditor.value || flowSaving.value), value => emit('pending-change', value), { immediate: true })
watch(() => props.modelValue, value => { const next = JSON.stringify(value || { node_settings: {}, node_times: {} }); if (next !== lastEmitted.value) { draft.value = cloneSettings(value); ensureAllNodes(); lastEmitted.value = JSON.stringify(draft.value) } }, { deep: true })
watch(() => props.nodes, ensureAllNodes, { deep: true, immediate: true })
watch(draft, value => { ensureCalibrationPhaseIds(value.node_settings); syncCalibrationPhaseTimes(value.node_settings, value.node_times); const next = JSON.stringify(value); if (next === lastEmitted.value) return; lastEmitted.value = next; emit('update:modelValue', cloneSettings(value)) }, { deep: true })
</script>

<style scoped>
.calibration-range-error{margin:var(--performance-field-error-gap) 0 0;color:var(--performance-field-error-color);font-size:var(--performance-field-error-font-size);line-height:var(--performance-field-error-line-height)}
.setting-disabled-reason{margin:4px 0;color:var(--color-text-secondary);font-size:14px;line-height:22px}.phase-save-error{color:var(--color-danger);font-size:14px;line-height:22px}
.distribution-settings{display:flex;flex-direction:column;gap:var(--spacing-3);margin-top:var(--spacing-3)}.distribution-settings :deep(.performance-radio-group){gap:var(--spacing-6)!important}.distribution-rule-summary{display:flex;flex-direction:column;align-items:flex-start;gap:var(--spacing-2)}.distribution-rule-summary>strong{font-size:var(--font-size-md);line-height:22px}.distribution-rule-summary__row{display:flex;width:100%;flex-direction:column;gap:var(--spacing-1);margin:var(--spacing-1) 0 var(--spacing-2);padding:var(--spacing-4) var(--spacing-5);box-sizing:border-box;border-radius:var(--radius-sm);background:var(--performance-review-readonly-surface);color:var(--color-text-primary);font-size:var(--font-size-md);line-height:22px}.distribution-rule-card__header{display:flex;align-items:center;justify-content:space-between;margin-bottom:var(--spacing-1)}.distribution-rule-card__actions{display:flex;align-items:center;gap:var(--spacing-3)}.distribution-rule-card__actions :deep(.performance-icon-button){--performance-icon-button-size:20px;padding:2px}.distribution-rule-card__meta{display:flex;align-items:center;gap:var(--spacing-5);margin-bottom:var(--spacing-2)}.distribution-rule-card__label{color:var(--color-text-secondary)}.distribution-rule-card__conditions{display:flex;flex-direction:column}.distribution-rule-card__condition{display:flex;align-items:center;gap:var(--spacing-2)}.distribution-rule-card__rounding{display:flex;flex-direction:column;gap:var(--spacing-1);margin-top:var(--spacing-3)}.distribution-add-rule{margin-top:0}.distribution-scope-placeholder{padding:var(--spacing-3);border:1px dashed var(--color-line-control);border-radius:var(--radius-md);color:var(--color-text-secondary);font-size:var(--font-size-md);line-height:22px}.calibration-distribution-heading{display:flex;align-items:center;gap:var(--spacing-2)}.calibration-distribution-heading strong{font-size:var(--font-size-md);line-height:22px}.calibration-distribution-help{margin:var(--spacing-1) 0 0;color:var(--color-text-secondary);font-size:var(--font-size-md);line-height:22px}.calibration-heading h3{display:flex;align-items:center;gap:var(--spacing-1)}
.result-view-notice{margin-bottom:var(--spacing-3)}
.result-view-choices .performance-radio-group{display:flex;margin:8px 0 12px 24px;max-width:100%}
.result-view-choices :deep(.performance-radio-option){height:auto;min-height:22px;white-space:normal}
.result-view-choices :deep(.radio-label){white-space:normal}
.result-view-error{margin:4px 0;color:var(--performance-field-error-color);font-size:var(--font-size-md)}
.project-flow-settings{display:grid;width:100%;gap:16px}.flow-state{padding:32px;color:var(--performance-text-secondary);text-align:center}.flow-state--error{color:var(--performance-field-error-color)}.flow-node-card{width:100%;box-sizing:border-box;padding:24px 32px;border-radius:8px;background:var(--color-bg-card);box-shadow:0 1px 4px rgba(31,35,41,.05)}.flow-node-header{display:flex;align-items:flex-start;gap:12px}.flow-node-icon{display:flex;align-items:center;justify-content:center;width:40px;height:40px;border-radius:8px;background:var(--ui-page-background);color:var(--color-primary)}.flow-node-icon :deep(.stage-icon){width:24px;height:24px}.flow-node-heading{min-width:0;padding-top:3px}.flow-node-heading h2{margin:0;color:var(--color-text-primary);font-size:16px;line-height:24px}.flow-node-heading p{margin:4px 0 0;color:var(--performance-text-secondary);font-size:14px;line-height:22px}.node-settings{margin:20px 0 0 52px}.settings-heading{display:flex;align-items:flex-start;justify-content:space-between;gap:20px}.settings-heading h3,.node-settings h3{margin:0;color:var(--color-text-primary);font-size:14px;line-height:22px}.settings-heading p,.calibration-distribution-help,.setting-help{margin:4px 0 0;color:var(--performance-text-secondary);font-size:14px;line-height:22px}.outline-button{height:32px;padding:4px 20px;border:1px solid var(--performance-control-border);border-radius:6px;background:var(--color-bg-card);color:var(--color-text-primary);font:inherit;cursor:pointer}.invite-grid{display:grid;grid-template-columns:1fr 1fr;gap:32px;margin-top:16px;padding:16px;border-radius:8px;background:var(--ui-page-background)}.invite-summary{display:flex;flex-direction:column;gap:8px;margin-top:16px;padding:12px 16px;border-radius:6px;background:var(--ui-page-background)}.invite-summary div{display:flex;align-items:center;justify-content:space-between;gap:16px}.invite-summary span{color:var(--performance-text-secondary)}.invite-summary strong{color:var(--color-text-primary);font-weight:400}.invite-column{min-width:0}.field-label{display:block;margin:0 0 8px;color:var(--performance-text-secondary);font-size:14px;line-height:22px}.invite-count-label{margin-top:18px}.field-control{width:100%;height:32px;padding:4px 10px;border:1px solid var(--performance-control-border);border-radius:6px;background:var(--color-bg-card);color:var(--color-text-primary);font:inherit}.setting-value{margin:0;color:var(--color-text-primary);font-size:14px;line-height:22px}.number-field{display:flex;align-items:center;gap:8px;color:var(--performance-text-secondary);font-size:14px;line-height:32px}.number-field input{width:72px;height:32px;padding:4px 8px;box-sizing:border-box;border:1px solid var(--performance-control-border);border-radius:6px;background:var(--color-bg-card);font:inherit}.check-line{display:block;margin-top:8px}.calibration-heading{margin-top:20px}.required-mark{color:var(--performance-field-error-color)}.info-mark,.info-circle{display:inline-flex;align-items:center;justify-content:center;width:16px;height:16px;border-radius:50%;background:var(--color-primary);color:var(--color-bg-card);font-size:11px;font-style:normal}.info-mark{margin-left:4px}.calibration-summary{display:flex;align-items:center;gap:8px;margin-top:12px;padding:12px 16px;border-radius:6px;background:var(--performance-notice-info-background);color:var(--color-text-primary);font-size:14px;line-height:22px}.calibration-summary .link-button{margin-left:auto}.link-button,.text-button{padding:0;border:0;background:transparent;color:var(--color-primary);font:inherit;cursor:pointer}.calibration-phase{margin-top:20px}.phase-heading{display:flex;align-items:center;justify-content:space-between;margin-bottom:8px}.phase-heading :deep(.performance-icon-button){--performance-icon-button-size:24px;width:24px;height:24px}.phase-title{color:var(--color-text-primary);font-size:14px;line-height:22px}.rule-table{padding:var(--spacing-4) var(--spacing-5);border-radius:var(--radius-lg);background:var(--ui-page-background);color:var(--color-text-primary);font-size:var(--font-size-md);line-height:var(--performance-popover-line-height)}.rule-table-header,.rule-row{display:grid;grid-template-columns:var(--performance-rule-table-columns);align-items:center;column-gap:0;min-width:var(--performance-rule-table-min-width)}.rule-table-header{box-sizing:border-box;min-height:var(--performance-rule-table-header-height);padding-bottom:var(--spacing-2);border-bottom:var(--performance-popover-border-width) solid var(--color-line-divider);color:var(--color-text-secondary)}.rule-row{box-sizing:border-box;min-height:var(--performance-rule-table-row-height);padding:var(--spacing-3) 0;border-bottom:var(--performance-popover-border-width) solid var(--color-line-divider)}.rule-authorization{color:var(--color-text-primary)}.rule-actions{display:flex;gap:var(--spacing-2);white-space:nowrap}.text-button{padding:0;border:0;background:transparent;color:var(--color-primary);font:inherit;cursor:pointer}.add-rule{display:block;margin-top:12px}.add-phase{margin-top:12px}.result-view-settings h3{margin-bottom:12px}.result-view-settings :deep(.performance-checkbox){margin:8px 0}.setting-help{max-width:720px;margin-left:24px}
.reconsideration-settings{max-inline-size:var(--performance-reconsideration-picker-width)}
.reconsideration-settings h3{margin-bottom:var(--spacing-2);font-weight:var(--font-weight-semibold)}
.reconsideration-settings :deep(.reconsideration-handler-select.disabled){background:var(--color-surface-disabled)}
@media (max-width:800px){.flow-node-card{padding:var(--spacing-5)}.node-settings{margin-left:0}.invite-grid{grid-template-columns:1fr}.rule-table-scroll{overflow-x:auto}}
.rule-table-scroll{min-width:0;max-width:100%;overflow-x:auto}
.calibration-settings,.calibration-phase,.rule-table{min-width:0}.flow-node-card{min-width:0}
</style>
