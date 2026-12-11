<template>
  <div class="workflow-page">
    <PerformanceWorkflowErrors
      v-if="workflowErrors.length"
      v-model:expanded="errorsExpanded"
      :errors="workflowErrors"
      @check="checkWorkflow"
    />
    <div class="workflow-body">
      <section ref="workflowCanvas" class="workflow-canvas" aria-label="评估流程模板" @scroll.passive="updatePopoverPosition">
        <button class="template-entry" type="button">▣&nbsp;评估流程模板</button>
        <div class="flow-stack">
          <div class="system-node">项目启动</div>
          <button class="flow-connector" :disabled="workflowLocked" :class="{ open: popoverIndex === 0 }" aria-label="添加环节" type="button" @mouseenter="showPopover(0, $event)" @mouseleave="schedulePopoverClose" @focus="showPopover(0, $event)" @blur="schedulePopoverClose" @click="showPopover(0, $event)"><span class="flow-line"></span><span class="add-circle"><AddOutlinedIcon /></span><span class="flow-line"></span><span class="triangle"></span></button>
          <template v-for="(node, index) in businessNodes" :key="node.node_id">
            <div class="stage-node" :class="{ selected: selectedId === node.node_id }" role="button" tabindex="0" @click="selectNode(node.node_id)" @keydown.enter="selectNode(node.node_id)" @keydown.space.prevent="selectNode(node.node_id)">
              <span class="node-title-row">
                <span class="node-icon" aria-hidden="true"><PerformanceWorkflowStageIcon :type="node.node_type" :executor-role="node.executor_role_code" /></span>
                <span class="node-title">{{ node.name }}</span>
              </span>
              <span class="node-executor">执行人：{{ performanceExecutorDisplayLabel(node) }}</span>
              <button v-if="canDeleteNode(node)" class="delete-node" type="button" :aria-label="`删除${node.name}`" @click.stop="removeNode(node.node_id)"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true"><path d="M8 4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2h5a1 1 0 1 1 0 2h-1v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6H3a1 1 0 0 1 0-2h5ZM6 6v14h12V6H6Zm4 3a1 1 0 0 1 1 1v6a1 1 0 1 1-2 0v-6a1 1 0 0 1 1-1Zm4 0a1 1 0 0 1 1 1v6a1 1 0 1 1-2 0v-6a1 1 0 0 1 1-1Z" fill="currentColor" /></svg></button>
            </div>
            <button v-if="canAddAtConnector(index + 1)" class="flow-connector" :class="{ open: popoverIndex === index + 1 }" aria-label="添加环节" type="button" @mouseenter="showPopover(index + 1, $event)" @mouseleave="schedulePopoverClose" @focus="showPopover(index + 1, $event)" @blur="schedulePopoverClose" @click="showPopover(index + 1, $event)"><span class="flow-line"></span><span class="add-circle"><AddOutlinedIcon /></span><span class="flow-line"></span><span class="triangle"></span></button>
            <div v-else class="flow-connector flow-connector--passive" aria-hidden="true"><span class="flow-line"></span><span class="triangle"></span></div>
          </template>
          <div class="system-node">项目结束</div>
        </div>
      </section>
      <aside class="config-panel">
        <template v-if="selectedNode">
          <div class="panel-title">{{ selectedNode.node_type === 'result_reconsideration' ? '复议型环节' : standardNodeLabel(selectedNode.node_type) }}</div>
          <div class="panel-scroll">
            <div class="panel-form">
              <WorkflowNodeBasicFields :node="selectedNode" :locked="locked" />
              <div class="form-row">
                <div class="form-label"><span>环节名称</span><span class="required-mark">*</span></div>
                <input v-model="selectedNode.name" class="form-control ui-field-state" :disabled="locked('name')" />
              </div>
              <div class="form-row">
                <div class="form-label">环节描述</div>
                <PerformanceTextField v-model="selectedNode.description" type="textarea" :disabled="locked('description')" />
              </div>
              <PerformanceMultiExecutorField
                v-if="selectedNode.node_type === 'result_reconsideration'"
                :model-value="resultReconsiderationExecutorConfig"
                :disabled="locked('executor_config')"
                :people-options="specifiedPeopleOptions"
                :error="resultExecutorError"
                @open-people="loadSpecifiedPeople"
                @update:model-value="updateResultExecutorConfig"
              />
              <div v-if="selectedNode.node_type === 'result_reconsideration'" class="appeal-prompt-setting">
                <div class="appeal-prompt-header">
                  <div class="appeal-prompt-label"><h4>发起复议提示</h4></div>
                  <button ref="appealPreviewButton" class="appeal-preview-button" type="button" @mouseenter="scheduleAppealPreview" @mouseleave="hideAppealPreview" @focus="showAppealPreview" @blur="hideAppealPreview">预览</button>
                </div>
                <div class="appeal-prompt-control">
                  <div class="appeal-prompt-help">此提示内容将在被评估人填写复议理由时展示</div>
                <button class="appeal-prompt-edit" type="button" :disabled="locked('appeal_prompt_content')" @click="openAppealPromptEditor">
                  <span class="appeal-edit-icon" aria-hidden="true"><svg width="14" height="14" viewBox="0 0 24 24" fill="none"><path d="m17.57 7.244-.006-.006.37-.37a1 1 0 0 0 .001-1.412l-3.434-3.453-.002-.002a1 1 0 0 0-1.414 0l-.705.706.01.01L2 13.186V17a1 1 0 0 0 1 1h3.814L17.57 7.244Zm-3.273.389-2.015-2.015 1.487-1.515 2.023 2.034-1.495 1.496Zm-3.415-.587 2.002 2.002-6.913 6.92h-.004l-1.934-1.935v-.003l6.849-6.984ZM3 20a1 1 0 1 0 0 2h18a1 1 0 0 0 0-2H3Z" fill="currentColor" /></svg></span>编辑
                </button>
                </div>
              </div>
              <WorkflowFixedExecutorField
                v-if="fixedExecutorOptionByNodeType[selectedNode.node_type]"
                :executor="fixedExecutorOptionByNodeType[selectedNode.node_type]"
              />
              <PerformanceSwitchSettingRow
                v-if="selectedNode.node_type === 'result_view'"
                class="subject-confirm-setting"
                :model-value="Boolean(selectedNode.subject_confirm_required)"
                label="需要被评估人确认绩效结果"
                :disabled="locked('subject_confirm_required')"
                @update:model-value="updateSubjectConfirmation"
              />
              <div v-if="selectedNode.node_type === 'calibration'" class="calibration-reason-setting">
                <PerformanceSwitchSettingRow
                  class="calibration-reason-setting__title"
                  :model-value="Boolean(selectedNode.calibration_reason_enabled)"
                  label="填写调整原因"
                  :disabled="locked('calibration_reason_enabled')"
                  @update:model-value="updateCalibrationReasonEnabled"
                />
                <div class="calibration-reason-setting__help">在校准时调整评分或评级结果，需填写原因</div>
                <PerformanceCheckbox
                  v-if="selectedNode.calibration_reason_enabled"
                  class="calibration-reason-setting__required"
                  :model-value="Boolean(selectedNode.calibration_reason_required)"
                  label="必填"
                  :disabled="locked('calibration_reason_required')"
                  @update:model-value="selectedNode.calibration_reason_required = $event"
                />
              </div>
              <div v-if="selectedNode.node_type === 'reviewer_360_invite' && selectedNodeHasPrevious" class="previous-node-setting">
                <PerformanceSwitchSettingRow
                  v-model="selectedNode.require_previous_node_completion"
                  label="设置执行人需完成上一环节任务"
                  :info="previousNodeCompletionInfo"
                  info-color="#3370ff"
                  :disabled="locked('require_previous_node_completion')"
                />
              </div>
              <WorkflowExecutorField
                v-if="selectableExecutorNodeTypes.includes(selectedNode.node_type)"
                v-model="selectedExecutorMode"
                v-model:executor-types="selectedNode.executor_types"
                :options="selectedExecutorModeOptions"
                :manager-level-options="selectedManagerLevelOptions"
                :mode-disabled="locked('executor_label')"
                :types-disabled="locked('executor_types')"
              />
              <template v-if="selectedNode.node_type === 'evaluation'">
                <div class="form-row evaluation-type-row">
                  <h4 class="font-medium">评估类型</h4>
                  <div class="ud__radio-group">
                    <label v-for="option in evaluationTypeOptions" :key="option.value" class="ud__radio__wrapper" :class="{ 'ud__radio__wrapper--checked': selectedNode.evaluation_type === option.value, 'ud__radio__wrapper--disable': evaluationTypeDisabled }">
                      <span class="ud__radio">
                        <input v-model="selectedNode.evaluation_type" class="ud__radio__input" type="radio" :value="option.value" :disabled="evaluationTypeDisabled" />
                        <span class="ud__radio__wallpaper" />
                        <span class="ud__radio__checked-ink" />
                      </span>
                      <span class="ud__radio__label-content">
                        <span class="radio-label-inner"><span>{{ option.label }}</span><span class="radio-info-icon" aria-hidden="true"><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" data-icon="InfoOutlined"><path d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm0 2C5.925 23 1 18.075 1 12S5.925 1 12 1s11 4.925 11 11-4.925 11-11 11Zm-1-7.5v-4a1 1 0 1 1 0-2h1.004c.55 0 .998.445.998.996.003 1.668-.002 3.336-.002 5.004h.5a1 1 0 1 1 0 2h-3a1 1 0 1 1 0-2h.5Zm1-7a1 1 0 1 1 0-2 1 1 0 0 1 0 2Z" fill="currentColor" /></svg></span></span>
                      </span>
                    </label>
                  </div>
                </div>
                <div v-if="selectedExecutorMode === '360°评估人'" class="invite-executor-setting">
                  <PerformanceSwitchSettingRow
                    class="invite-executor-title-row"
                    v-model="selectedNode.allow_invite_other_executors"
                    label="允许邀请其他评估环节执行人"
                    :info="inviteInfoLines"
                    :info-delay="138"
                    :disabled="locked('allow_invite_other_executors')"
                  />
                  <div v-if="selectedNode.allow_invite_other_executors" class="invite-scope-panel" :class="{ 'invite-scope-panel--error': inviteValidationNodeId === selectedNode.node_id }">
                    <div class="invite-scope-heading">选择允许邀请的执行人角色</div>
                    <div class="invite-scope-radio-group">
                      <label v-for="option in inviteScopeOptions" :key="option.value" class="ud__radio__wrapper" :class="{ 'ud__radio__wrapper--checked': selectedNode.invite_executor_scope === option.value }">
                        <span class="ud__radio">
                          <input v-model="selectedNode.invite_executor_scope" class="ud__radio__input" type="radio" :value="option.value" :disabled="locked('invite_executor_scope')" />
                          <span class="ud__radio__wallpaper" />
                          <span class="ud__radio__checked-ink" />
                        </span>
                        <span class="ud__radio__label-content">{{ option.label }}</span>
                      </label>
                    </div>
                    <div v-if="selectedNode.invite_executor_scope === 'PARTIAL'" class="invite-role-control">
                      <PerformanceRoleMultiSelect v-model="selectedNode.invite_executor_types" :options="inviteExecutorOptions" :disabled="locked('invite_executor_types')" :aria-invalid="inviteValidationNodeId === selectedNode.node_id" />
                      <span v-if="inviteValidationNodeId === selectedNode.node_id" class="invite-role-error">请选择允许邀请的执行人角色</span>
                    </div>
                  </div>
                </div>
                <div class="final-result-setting">
                  <div class="final-result-row">
                    <span class="final-result-label">设置此环节绩效结果为最终结果</span>
                    <div class="final-result-switch-anchor">
                      <PerformanceInfoPopover v-if="isFinalResultRestricted" :content="finalResultRestrictionMessage" variant="disabled-action" width="auto" :delay="138">
                        <UiSwitch v-model="selectedNode.include_final_result" :disabled="finalResultDisabled" aria-label="设置此环节绩效结果为最终结果" />
                      </PerformanceInfoPopover>
                      <UiSwitch v-else v-model="selectedNode.include_final_result" :disabled="finalResultDisabled" aria-label="设置此环节绩效结果为最终结果" />
                    </div>
                  </div>
                  <div v-if="selectedNode.include_final_result" class="final-result-help">设置了最终绩效结果的环节必须在评估内容中添加评估型问题</div>
                </div>
              </template>
            </div>
          </div>
        </template>
        <div v-else class="empty-panel">没有选中任何环节</div>
      </aside>
    </div>
    <Teleport to="body">
      <div v-if="appealPreviewVisible" class="appeal-preview-popover" role="dialog" aria-label="发起复议预览" :style="appealPreviewStyle" @mouseenter="cancelAppealPreviewHide" @mouseleave="hideAppealPreview">
        <div class="appeal-preview-relative">
          <div class="appeal-preview-overlay" aria-hidden="true"></div>
          <div class="appeal-preview-modal">
            <div class="appeal-preview-header">
              <div class="appeal-preview-title">发起复议</div>
              <div class="appeal-preview-description">确定发起复议后，{{ appealExecutorDescription }}会收到通知并负责跟进</div>
            </div>
            <div class="appeal-preview-body">
              <div class="appeal-preview-notice">
                <span class="appeal-preview-notice-icon" aria-hidden="true"><svg width="16" height="16" viewBox="0 0 24 24" fill="none"><path d="M13 7.5a1 1 0 1 0-2 0 1 1 0 0 0 2 0Zm-2 4v4h-.5a1 1 0 1 0 0 2h3a1 1 0 1 0 0-2H13c0-.667 0-1.333.002-2 0-1.001.002-2.002 0-3.004a.998.998 0 0 0-.998-.996H11a1 1 0 1 0 0 2Z" fill="#fff" /></svg></span>
                <div class="appeal-preview-notice-main">{{ selectedNode?.appeal_prompt_content || DEFAULT_APPEAL_PROMPT }}</div>
              </div>
              <div class="appeal-preview-textarea">
                <textarea placeholder="请输入复议理由" readonly aria-label="复议理由" />
                <span class="appeal-preview-textarea-suffix" aria-hidden="true"></span>
              </div>
            </div>
            <div class="appeal-preview-footer"><div class="appeal-preview-actions"><button type="button">确定</button><button type="button">取消</button></div></div>
          </div>
        </div>
      </div>
    </Teleport>
    <Teleport to="body">
      <div v-if="appealPromptEditorOpen" class="appeal-modal-mask" @click.self="closeAppealPromptEditor">
        <section class="appeal-modal" role="dialog" aria-modal="true" aria-labelledby="appeal-modal-title">
          <header class="appeal-modal-header"><div id="appeal-modal-title">发起复议提示</div><button class="appeal-modal-close" type="button" aria-label="关闭" @click="closeAppealPromptEditor">×</button></header>
          <div class="appeal-modal-body">
            <PerformanceFormField v-model="appealPromptDraft" textarea label="提示文案" input-id="appeal-prompt-input" :maxlength="1500" show-count required />
            <PerformanceFormField v-model="appealReasonInstructionDraft" textarea label="填写说明" input-id="appeal-reason-instruction-input" :maxlength="1000" show-count required />
          </div>
          <footer class="appeal-modal-footer"><button class="appeal-button appeal-button--primary" type="button" @click="saveAppealPrompt">保存</button><button class="appeal-button" type="button" @click="closeAppealPromptEditor">取消</button></footer>
        </section>
      </div>
    </Teleport>
    <Teleport to="body">
      <div v-if="popoverIndex !== null" ref="stagePopover" class="stage-popover" :style="popoverPositionStyle" @mouseenter="cancelPopoverClose" @mouseleave="schedulePopoverClose">
        <svg class="popover-arrow" :style="{ top: `${popoverArrowCenter}px` }" width="8" height="16" viewBox="0 0 8 16" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true"><path d="M-.5 8v8h1c0-1.553.664-3.033 1.825-4.065l3.166-2.814a1.5 1.5 0 000-2.242L2.325 4.065A5.438 5.438 0 01.5 0h-1v8z" /></svg>
        <div class="stage-popover-content">
          <div class="popover-title">可添加环节</div>
          <button v-for="option in availableAddableOptions" :key="option.type" class="popover-stage" type="button" @click="addNode(option.type)"><span class="popover-icon" aria-hidden="true"><PerformanceWorkflowStageIcon :type="option.type" /></span>{{ option.label }}</button>
        </div>
      </div>
    </Teleport>
    <div v-if="saving" class="save-state">保存中…</div>
  </div>
</template>

<script setup lang="ts">
import { isAxiosError } from 'axios'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { performanceTemplateApi, type PerformanceWorkflowNode } from '@/api/performance'
import AddOutlinedIcon from '@/components/performance/AddOutlinedIcon.vue'
import PerformanceCheckbox from '@/components/performance/PerformanceCheckbox.vue'
import PerformanceFormField from '@/components/performance/PerformanceFormField.vue'
import PerformanceTextField from '@/components/performance/PerformanceTextField.vue'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import PerformanceSwitchSettingRow from '@/components/performance/PerformanceSwitchSettingRow.vue'
import PerformanceInfoPopover from '@/components/performance/PerformanceInfoPopover.vue'
import WorkflowFixedExecutorField from '@/components/performance/WorkflowFixedExecutorField.vue'
import WorkflowExecutorField from '@/components/performance/WorkflowExecutorField.vue'
import PerformanceMultiExecutorField from '@/components/performance/PerformanceMultiExecutorField.vue'
import PerformanceWorkflowErrors from '@/components/performance/PerformanceWorkflowErrors.vue'
import WorkflowNodeBasicFields from '@/components/performance/WorkflowNodeBasicFields.vue'
import {
  ASSESSMENT_ROLE_CODES,
  PERFORMANCE_EXECUTOR_OPTIONS,
  REAL_LINE_MANAGER_LEVEL_OPTIONS,
  RESULT_COMMUNICATION_EXECUTOR_OPTIONS,
  REVIEWER_360_CONFIRM_MANAGER_LEVEL_OPTIONS,
  CALIBRATION_EXECUTOR_OPTION,
  SUBJECT_EXECUTOR_OPTION,
  performanceExecutorDisplayLabel,
} from '@/components/performance/performanceExecutorOptions'
import type { PerformanceExecutorOption } from '@/components/performance/performanceExecutorOptions'
import type { PerformanceExecutorConfig, PerformanceExecutorPerson } from '@/api/performance'
import PerformanceRoleMultiSelect from '@/components/performance/PerformanceRoleMultiSelect.vue'
import PerformanceWorkflowStageIcon from './PerformanceWorkflowStageIcon.vue'

const props = defineProps<{ templateId?: number | null }>()
const emit = defineEmits<{ (e: 'back'): void; (e: 'next'): void }>()
const saving = ref(false)
const popoverIndex = ref<number | null>(null)
const workflowCanvas = ref<HTMLElement | null>(null)
const stagePopover = ref<HTMLElement | null>(null)
const popoverArrowCenter = ref(16)
const popoverPositionStyle = ref<Record<string, string>>({ transform: 'translate3d(0, 0, 0)', visibility: 'hidden' })
let activeConnector: HTMLElement | null = null
let popoverResizeObserver: ResizeObserver | null = null
let popoverCloseTimer: ReturnType<typeof setTimeout> | null = null
const selectedId = ref<string | null>(null)
const workflowLocked = ref(false)
const promptLocked = ref(false)
const originalNodes = ref<PerformanceWorkflowNode[]>([])
const inviteValidationNodeId = ref<string | null>(null)
const workflowErrors = ref<string[]>([])
const errorsExpanded = ref(true)
const appealPromptEditorOpen = ref(false)
const appealPromptDraft = ref('')
const appealReasonInstructionDraft = ref('')
const appealPreviewButton = ref<HTMLElement | null>(null)
const appealPreviewVisible = ref(false)
const appealPreviewStyle = ref<Record<string, string>>({})
let appealPreviewTimer: ReturnType<typeof setTimeout> | null = null
let appealPreviewHideTimer: ReturnType<typeof setTimeout> | null = null
const DEFAULT_APPEAL_PROMPT = '如果你不认可本次绩效结果，请详细说明复议原因并提供事实依据'
const DEFAULT_APPEAL_REASON_INSTRUCTION = '请输入复议理由'
const executorLevelLabel: Record<string, string> = {
  DIRECT_MANAGER: '直属上级', LEVEL_1_MANAGER: '隔 1 级上级', LEVEL_2_MANAGER: '隔 2 级上级', LEVEL_3_MANAGER_PLUS: '隔 3 级上级及以上', CURRENT_DEPARTMENT: '所属部门负责人',
  PARENT_DEPARTMENT: '隔级部门负责人', LEVEL_1_DEPARTMENT: '所属一级部门负责人',
}
const appealExecutorDescription = computed(() => {
  const roles = selectedNode.value?.executor_config?.roles || [{ type: 'HRBP' as const }]
  const labels = roles.flatMap((role) => {
    if (role.type === 'HRBP') return ['HRBP']
    if (role.type === 'SPECIFIED_PERSON') return role.people.map((person) => person.display_name)
    return role.levels.map((level) => executorLevelLabel[level] || level)
  }).filter(Boolean)
  return labels.length ? labels.join('、') : 'HRBP'
})
const businessNodes = ref<PerformanceWorkflowNode[]>([
  { node_id: 'evaluation-1', node_type: 'evaluation', name: '评估型环节', description: '', order: 1, executor_types: ['DIRECT_MANAGER'], executor_label: '实线上级', executor_role_code: ASSESSMENT_ROLE_CODES.LINE_MANAGER, evaluation_type: 'SINGLE', include_final_result: false, system: false, allow_invite_other_executors: false, invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: false },
  { node_id: 'result-view-1', node_type: 'result_view', name: '绩效结果查看环节', description: '', order: 2, executor_types: ['SUBJECT'], executor_label: '被评估人', executor_role_code: ASSESSMENT_ROLE_CODES.REVIEWEE, evaluation_type: null, include_final_result: false, system: true, allow_invite_other_executors: false, invite_executor_scope: 'ALL', invite_executor_types: [], require_previous_node_completion: false, subject_confirm_required: false },
])
const selectedNode = computed(() => businessNodes.value.find((node) => node.node_id === selectedId.value))
const specifiedPeopleOptions = ref<PerformanceExecutorPerson[]>([])
const resultExecutorError = ref('')
const resultReconsiderationExecutorConfig = computed<PerformanceExecutorConfig>({
  get: () => selectedNode.value?.executor_config || { mode: 'MULTI_ROLE', roles: [{ type: 'HRBP' }] },
  set: (value) => updateResultExecutorConfig(value),
})
async function loadSpecifiedPeople() {
  if (specifiedPeopleOptions.value.length) return
  try { specifiedPeopleOptions.value = await performanceTemplateApi.peopleOptions() } catch { resultExecutorError.value = '指定人员列表加载失败，请稍后重试' }
}
function updateResultExecutorConfig(value: PerformanceExecutorConfig) {
  if (locked('executor_config') || !selectedNode.value || selectedNode.value.node_type !== 'result_reconsideration') return
  selectedNode.value.executor_config = value
  selectedNode.value.executor_types = value.roles.flatMap((role) => role.type === 'REAL_LINE_MANAGER' || role.type === 'DEPARTMENT_HEAD' ? role.levels : role.type === 'HRBP' ? ['HRBP'] : ['SPECIFIED_PERSON'])
  selectedNode.value.executor_label = value.roles.map((role) => ({ REAL_LINE_MANAGER: '实线上级', HRBP: 'HRBP', DEPARTMENT_HEAD: '部门负责人', SPECIFIED_PERSON: '指定人员' }[role.type])).join('、')
  resultExecutorError.value = ''
}
function openAppealPromptEditor() {
  if (promptLocked.value || !selectedNode.value || selectedNode.value.node_type !== 'result_reconsideration') return
  appealPromptDraft.value = selectedNode.value.appeal_prompt_content || DEFAULT_APPEAL_PROMPT
  appealReasonInstructionDraft.value = selectedNode.value.appeal_reason_instruction || DEFAULT_APPEAL_REASON_INSTRUCTION
  appealPromptEditorOpen.value = true
}
function closeAppealPromptEditor() { appealPromptEditorOpen.value = false }
function saveAppealPrompt() {
  if (promptLocked.value || !selectedNode.value || selectedNode.value.node_type !== 'result_reconsideration') return
  const value = appealPromptDraft.value.trim()
  const instruction = appealReasonInstructionDraft.value.trim()
  selectedNode.value.appeal_prompt_content = value || DEFAULT_APPEAL_PROMPT
  selectedNode.value.appeal_reason_instruction = instruction || DEFAULT_APPEAL_REASON_INSTRUCTION
  closeAppealPromptEditor()
}
function updateAppealPreviewPosition() {
  const button = appealPreviewButton.value
  if (!button) return
  const rect = button.getBoundingClientRect()
  const width = 421.333
  const height = 234.854
  const left = Math.min(Math.max(16, rect.right - width), Math.max(16, window.innerWidth - width - 16))
  const top = Math.max(16, rect.top - height - 8)
  appealPreviewStyle.value = { left: `${left}px`, top: `${top}px` }
}
function showAppealPreview() {
  if (appealPreviewTimer) { clearTimeout(appealPreviewTimer); appealPreviewTimer = null }
  if (appealPreviewHideTimer) { clearTimeout(appealPreviewHideTimer); appealPreviewHideTimer = null }
  appealPreviewVisible.value = true
  void nextTick(updateAppealPreviewPosition)
}
function scheduleAppealPreview() {
  if (appealPreviewTimer) clearTimeout(appealPreviewTimer)
  appealPreviewTimer = setTimeout(() => { appealPreviewTimer = null; showAppealPreview() }, 118)
}
function cancelAppealPreviewHide() {
  if (appealPreviewHideTimer) { clearTimeout(appealPreviewHideTimer); appealPreviewHideTimer = null }
}
function hideAppealPreview() {
  if (appealPreviewTimer) { clearTimeout(appealPreviewTimer); appealPreviewTimer = null }
  cancelAppealPreviewHide()
  appealPreviewVisible.value = false
}
const selectedNodeHasPrevious = computed(() => businessNodes.value.findIndex((node) => node.node_id === selectedId.value) > 0)
const evaluationNodeCount = computed(() => businessNodes.value.filter((node) => node.node_type === 'evaluation').length)
const executorModeOptions = PERFORMANCE_EXECUTOR_OPTIONS
const resultCommunicationExecutorModeOptions = RESULT_COMMUNICATION_EXECUTOR_OPTIONS
const subjectExecutorOption = SUBJECT_EXECUTOR_OPTION
const calibrationExecutorOption = CALIBRATION_EXECUTOR_OPTION
const fixedExecutorOptionByNodeType: Record<string, PerformanceExecutorOption> = {
  work_summary: subjectExecutorOption,
  reviewer_360_invite: subjectExecutorOption,
  result_view: subjectExecutorOption,
  calibration: calibrationExecutorOption,
}
const executorOptions = REAL_LINE_MANAGER_LEVEL_OPTIONS
const reviewer360ConfirmExecutorOptions = REVIEWER_360_CONFIRM_MANAGER_LEVEL_OPTIONS
const selectableExecutorNodeTypes = ['evaluation', 'result_communication', 'reviewer_360_confirm']
const evaluationTypeOptions = [{ value: 'SINGLE' as const, label: '单人评估' }, { value: 'MULTI' as const, label: '多人评估' }]
const inviteScopeOptions = [{ value: 'ALL' as const, label: '全部执行人' }, { value: 'PARTIAL' as const, label: '部分执行人' }]
const inviteInfoLines = [
  '此设置默认关闭，以避免同一评估人重复收到多个环节内容相同的评估任务。建议仅在本环节和其他评估环节的评估内容不相同时再开启此项。此设置在项目启动后仍允许修改。',
  '开启后，可邀请其他环节的执行人角色作为 360° 评估人。',
  '不属于“其他评估环节执行人”的人员，可正常邀请，不受此设置影响。',
]
const previousNodeCompletionInfo = '上一环节的执行人完成环节任务后，当前环节的执行人才可以完成此任务'
const standardAddableOptions = [
  { type: 'work_summary', label: '工作总结环节' },
  { type: 'reviewer_360_invite', label: '360°邀请环节' },
  { type: 'reviewer_360_confirm', label: '360°确认环节' },
  { type: 'evaluation', label: '评估型环节' },
  { type: 'calibration', label: '校准环节' },
  { type: 'result_communication', label: '结果沟通环节', defaultName: '结果沟通' },
]
const resultReconsiderationOption = { type: 'result_reconsideration', label: '结果复议处理', defaultName: '结果复议处理' }
const standardNodeLabels: Record<string, string> = {
  evaluation: '评估型环节',
  result_view: '绩效结果查看环节',
  result_reconsideration: '结果复议处理',
  work_summary: '工作总结环节',
  reviewer_360_invite: '360°邀请环节',
  reviewer_360_confirm: '360°确认环节',
  calibration: '校准环节',
  result_communication: '结果沟通环节',
}
const selectedExecutorModeOptions = computed(() => ['result_communication', 'reviewer_360_confirm'].includes(selectedNode.value?.node_type || '') ? resultCommunicationExecutorModeOptions : executorModeOptions)
const selectedManagerLevelOptions = computed(() => selectedNode.value?.node_type === 'reviewer_360_confirm' ? reviewer360ConfirmExecutorOptions : executorOptions)
const selectedExecutorOption = computed(() => {
  const code = selectedNode.value?.executor_role_code
  return code ? executorModeOptions.find(option => option.roleCode === code) : undefined
})
const selectedExecutorMode = computed({
  get: () => selectedNode.value && selectableExecutorNodeTypes.includes(selectedNode.value.node_type) ? (selectedExecutorOption.value?.label || selectedNode.value.executor_label || '实线上级') : '',
  set: (value: string) => {
    if (locked('executor_label') || !selectedNode.value || !selectableExecutorNodeTypes.includes(selectedNode.value.node_type)) return
    const option = executorModeOptions.find(item => item.label === value)
    if (!option) return
    selectedNode.value.executor_label = option.label
    selectedNode.value.executor_role_code = option.roleCode
    selectedNode.value.executor_types = option.type === 'REAL_LINE_MANAGER'
      ? selectedNode.value.executor_types.filter(type => executorOptions.some(level => level.type === type))
      : [option.type]
    if (selectedNode.value.node_type !== 'evaluation') {
      if (option.type === 'REAL_LINE_MANAGER' && !selectedNode.value.executor_types.length) selectedNode.value.executor_types = ['DIRECT_MANAGER']
      return
    }
    applyExecutorSelectionDefaults(selectedNode.value)
  },
})
const fixedEvaluationType = computed<'SINGLE' | 'MULTI' | null>(() => {
  const code = selectedNode.value?.executor_role_code
  if (code === ASSESSMENT_ROLE_CODES.REVIEWER_360) return 'MULTI'
  if (code === ASSESSMENT_ROLE_CODES.REVIEWEE || code === ASSESSMENT_ROLE_CODES.LINE_MANAGER) return 'SINGLE'
  return null
})
const isEvaluationTypeFixed = computed(() => selectedNode.value?.node_type === 'evaluation' && fixedEvaluationType.value !== null)
const isFinalResultRestricted = computed(() => selectedNode.value?.node_type === 'evaluation'
  && (([ASSESSMENT_ROLE_CODES.REVIEWEE, ASSESSMENT_ROLE_CODES.REVIEWER_360, ASSESSMENT_ROLE_CODES.DOTTED_MANAGER] as string[]).includes(selectedNode.value.executor_role_code || '')))
const evaluationTypeDisabled = computed(() => locked('evaluation_type') || isEvaluationTypeFixed.value)
const finalResultDisabled = computed(() => locked('include_final_result') || isFinalResultRestricted.value)
const finalResultRestrictionMessage = computed(() => `执行人为${selectedExecutorMode.value}时无法开启此功能。`)
const inviteExecutorOptions = computed(() => {
  const currentId = selectedNode.value?.node_id
  return [...new Set(businessNodes.value
    .filter((node) => node.node_type === 'evaluation' && node.node_id !== currentId && node.executor_label)
    .map((node) => node.executor_label))]
})
function ensureInviteDefaults(node: PerformanceWorkflowNode) {
  node.allow_invite_other_executors ??= false
  node.invite_executor_scope ??= 'ALL'
  node.invite_executor_types ??= []
  node.require_previous_node_completion ??= false
}
function candidateRolesFor(node: PerformanceWorkflowNode) {
  return new Set(businessNodes.value
    .filter((other) => other.node_type === 'evaluation' && other.node_id !== node.node_id && other.executor_label)
    .map((other) => other.executor_label))
}
function pruneInviteSelections() {
  for (const node of businessNodes.value) {
    ensureInviteDefaults(node)
    const allowed = candidateRolesFor(node)
    const filtered = [...new Set(node.invite_executor_types.filter((role) => allowed.has(role)))]
    if (filtered.length !== node.invite_executor_types.length || filtered.some((role, index) => role !== node.invite_executor_types[index])) node.invite_executor_types = filtered
  }
}
function invalidInviteNodeId() {
  const reviewers = businessNodes.value.filter((node) => node.executor_role_code === ASSESSMENT_ROLE_CODES.REVIEWER_360)
  const invalid = reviewers.filter((node) => node.allow_invite_other_executors && node.invite_executor_scope === 'PARTIAL' && node.invite_executor_types.length === 0)
  return reviewers.length > 0 && invalid.length === reviewers.length ? invalid[0].node_id : null
}
function normalizeRestrictedExecutor(node: PerformanceWorkflowNode) {
  if (node.node_type !== 'evaluation') return
  const code = node.executor_role_code
  if (code === ASSESSMENT_ROLE_CODES.REVIEWEE) { node.executor_types = ['SUBJECT']; node.evaluation_type = 'SINGLE' }
  else if (code === ASSESSMENT_ROLE_CODES.REVIEWER_360) { node.executor_types = ['REVIEWER_360']; node.evaluation_type = 'MULTI' }
  else if (code === ASSESSMENT_ROLE_CODES.LINE_MANAGER) { node.evaluation_type = 'SINGLE'; return }
  else if (code === ASSESSMENT_ROLE_CODES.DOTTED_MANAGER) { node.executor_types = ['VIRTUAL_LINE_MANAGER']; node.include_final_result = false; return }
  else if (code === ASSESSMENT_ROLE_CODES.METRIC_EVALUATOR) { node.executor_types = ['INDICATOR_EVALUATOR']; return }
  else return
  node.include_final_result = false
}
function normalizeSharedManagerExecutor(node: PerformanceWorkflowNode) {
  if (!['result_communication', 'reviewer_360_confirm'].includes(node.node_type)) return
  if (node.executor_role_code !== ASSESSMENT_ROLE_CODES.LINE_MANAGER && node.executor_role_code !== ASSESSMENT_ROLE_CODES.DOTTED_MANAGER) {
    node.executor_role_code = ASSESSMENT_ROLE_CODES.LINE_MANAGER
    node.executor_label = '实线上级'
  }
  if (node.executor_role_code === ASSESSMENT_ROLE_CODES.DOTTED_MANAGER) {
    node.executor_label = '虚线上级'
    node.executor_types = ['VIRTUAL_LINE_MANAGER']
    return
  }
  if (node.node_type === 'reviewer_360_confirm') {
    const allowed = new Set(reviewer360ConfirmExecutorOptions.map((option) => option.type))
    node.executor_types = [...new Set(node.executor_types.filter((type) => allowed.has(type)))]
  }
  if (node.executor_types.length === 0) node.executor_types = ['DIRECT_MANAGER']
}
function normalizeFixedSubjectExecutor(node: PerformanceWorkflowNode) {
  if (!['work_summary', 'reviewer_360_invite', 'result_view'].includes(node.node_type)) return
  node.executor_label = SUBJECT_EXECUTOR_OPTION.label
  node.executor_types = [SUBJECT_EXECUTOR_OPTION.type]
}
function normalizeSubjectConfirmation(node: PerformanceWorkflowNode) {
  node.subject_confirm_required = node.node_type === 'result_view' ? Boolean(node.subject_confirm_required) : false
}
function normalizeCalibrationExecutor(node: PerformanceWorkflowNode) {
  if (node.node_type !== 'calibration') return
  node.executor_label = calibrationExecutorOption.label
  node.executor_types = [calibrationExecutorOption.type]
}
function normalizeCalibrationReason(node: PerformanceWorkflowNode) {
  if (node.node_type !== 'calibration') {
    node.calibration_reason_enabled = false
    node.calibration_reason_required = false
    return
  }
  node.calibration_reason_enabled ??= true
  node.calibration_reason_required = Boolean(node.calibration_reason_enabled && node.calibration_reason_required)
}
function normalizePreviousNodeRequirement(node: PerformanceWorkflowNode, index: number) {
  node.require_previous_node_completion = node.node_type === 'reviewer_360_invite' && index > 0
    ? Boolean(node.require_previous_node_completion)
    : false
}
function normalizeNode(node: PerformanceWorkflowNode, index: number) {
  ensureInviteDefaults(node)
  const option = fixedExecutorOptionByNodeType[node.node_type]
    || executorModeOptions.find(item => item.roleCode === node.executor_role_code)
    || executorModeOptions.find(item => item.label === node.executor_label)
  if (option) {
    node.executor_role_code = option.roleCode
    node.executor_label = option.label
  } else {
    node.executor_role_code = null
  }
  normalizeRestrictedExecutor(node)
  normalizeSharedManagerExecutor(node)
  normalizeFixedSubjectExecutor(node)
  normalizeSubjectConfirmation(node)
  normalizeCalibrationExecutor(node)
  normalizeCalibrationReason(node)
  normalizePreviousNodeRequirement(node, index)
  if (node.node_type === 'result_reconsideration') node.appeal_prompt_content ||= DEFAULT_APPEAL_PROMPT
  if (node.node_type === 'result_reconsideration') node.appeal_reason_instruction ||= DEFAULT_APPEAL_REASON_INSTRUCTION
}
function updateCalibrationReasonEnabled(enabled: boolean) {
  if (!selectedNode.value || selectedNode.value.node_type !== 'calibration') return
  selectedNode.value.calibration_reason_enabled = enabled
  if (!enabled) selectedNode.value.calibration_reason_required = false
}
function updateSubjectConfirmation(enabled: boolean) {
  if (!selectedNode.value || selectedNode.value.node_type !== 'result_view') return
  selectedNode.value.subject_confirm_required = enabled
}
function applyExecutorSelectionDefaults(node: PerformanceWorkflowNode) {
  if (node.node_type !== 'evaluation') return
  normalizeRestrictedExecutor(node)
  if (node.executor_role_code !== ASSESSMENT_ROLE_CODES.REVIEWEE && node.executor_role_code !== ASSESSMENT_ROLE_CODES.REVIEWER_360) {
    node.evaluation_type = 'SINGLE'
    node.include_final_result = false
  }
}
function standardNodeLabel(type: string) { return standardNodeLabels[type] ?? '流程环节' }
function addableOptionsAt(index: number) {
  if (workflowLocked.value) return []
  const previous = businessNodes.value[index - 1]?.node_type
  const hasType = (type: string) => businessNodes.value.some(node => node.node_type === type)
  if (previous === 'result_view') return hasType('result_reconsideration') ? [] : [resultReconsiderationOption]
  if (previous === 'result_reconsideration') return []
  return standardAddableOptions.filter(({ type }) => type === 'evaluation' || (
    !hasType(type) && (type !== 'reviewer_360_confirm' || previous === 'reviewer_360_invite')
  ))
}
function canAddAtConnector(index: number) { return addableOptionsAt(index).length > 0 }
const availableAddableOptions = computed(() => popoverIndex.value === null ? [] : addableOptionsAt(popoverIndex.value))
function cancelPopoverClose() { if (popoverCloseTimer !== null) { clearTimeout(popoverCloseTimer); popoverCloseTimer = null } }
function updatePopoverPosition() {
  const canvas = workflowCanvas.value
  const popover = stagePopover.value
  const addCircle = activeConnector?.querySelector<HTMLElement>('.add-circle')
  if (!canvas || !popover || !addCircle || !activeConnector) return
  const addRect = addCircle.getBoundingClientRect()
  const canvasRect = canvas.getBoundingClientRect()
  const popoverRect = popover.getBoundingClientRect()
  const popoverContent = popover.querySelector<HTMLElement>('.stage-popover-content')
  const viewportTop = Math.max(0, canvasRect.top)
  const viewportBottom = Math.min(window.innerHeight, canvasRect.bottom)
  const availableHeight = Math.max(0, viewportBottom - viewportTop)
  const naturalPopoverHeight = Math.min(popoverContent?.scrollHeight || popoverRect.height, availableHeight)
  const addCenterY = addRect.top + addRect.height / 2
  const topArrowAvailableHeight = Math.max(32, viewportBottom - (addCenterY - 16))
  const bottomArrowAvailableHeight = Math.max(32, addCenterY + 16 - viewportTop)
  const useTopArrow = naturalPopoverHeight <= topArrowAvailableHeight || topArrowAvailableHeight >= bottomArrowAvailableHeight
  const placementAvailableHeight = Math.min(availableHeight, useTopArrow ? topArrowAvailableHeight : bottomArrowAvailableHeight)
  const popoverHeight = Math.min(naturalPopoverHeight, placementAvailableHeight)
  popoverArrowCenter.value = useTopArrow ? 16 : Math.max(16, popoverHeight - 16)
  const top = addCenterY - popoverArrowCenter.value
  popoverPositionStyle.value = {
    transform: `translate3d(${addRect.right + 10 + window.scrollX}px, ${top + window.scrollY}px, 0)`,
    transformOrigin: `0 ${popoverArrowCenter.value}px`,
    maxHeight: `${placementAvailableHeight}px`,
    visibility: 'visible',
  }
}
function observePopoverSize() {
  popoverResizeObserver?.disconnect()
  if (typeof ResizeObserver === 'undefined' || !stagePopover.value) return
  popoverResizeObserver = new ResizeObserver(updatePopoverPosition)
  popoverResizeObserver.observe(stagePopover.value)
}
function showPopover(index: number, event?: Event) {
  if (!canAddAtConnector(index)) return
  const connector = event?.currentTarget
  if (connector instanceof HTMLElement) activeConnector = connector
  cancelPopoverClose()
  popoverPositionStyle.value = { transform: 'translate3d(0, 0, 0)', visibility: 'hidden' }
  popoverIndex.value = index
  void nextTick(() => { updatePopoverPosition(); observePopoverSize() })
}
function closePopover() { popoverIndex.value = null; activeConnector = null; popoverResizeObserver?.disconnect() }
function schedulePopoverClose() { cancelPopoverClose(); popoverCloseTimer = setTimeout(() => { closePopover(); popoverCloseTimer = null }, 120) }
function selectNode(id: string | null) { if (!id) return; selectedId.value = id; closePopover() }
function addNode(type: string) {
  const index = popoverIndex.value
  if (index === null) return
  const option = addableOptionsAt(index).find(item => item.type === type)
  if (!option) return
  const id = `${type}-${Date.now()}`
  const fixedExecutor = fixedExecutorOptionByNodeType[type]
  const isAppeal = type === 'result_reconsideration'
  businessNodes.value.splice(index, 0, {
    node_id: id,
    node_type: type,
    name: option.defaultName ?? option.label,
    description: '',
    order: 0,
    executor_types: isAppeal ? ['HRBP'] : [fixedExecutor?.type ?? 'DIRECT_MANAGER'],
    executor_role_code: isAppeal ? null : fixedExecutor?.roleCode ?? ASSESSMENT_ROLE_CODES.LINE_MANAGER,
    executor_label: isAppeal ? 'HRBP' : fixedExecutor?.label ?? '实线上级',
    executor_config: isAppeal ? { mode: 'MULTI_ROLE', roles: [{ type: 'HRBP' }] } : undefined,
    appeal_prompt_content: isAppeal ? DEFAULT_APPEAL_PROMPT : undefined,
    appeal_reason_instruction: isAppeal ? DEFAULT_APPEAL_REASON_INSTRUCTION : undefined,
    evaluation_type: type === 'evaluation' ? 'SINGLE' : null,
    include_final_result: false,
    system: false,
    allow_invite_other_executors: false,
    invite_executor_scope: 'ALL',
    invite_executor_types: [],
    require_previous_node_completion: false,
    calibration_reason_enabled: false,
    calibration_reason_required: false,
  })
  selectNode(id)
  renumber()
}
function canDeleteNode(node: PerformanceWorkflowNode) { return !workflowLocked.value && !node.system && (node.node_type !== 'evaluation' || evaluationNodeCount.value > 1) }
function removeNode(id: string | null) { if (!id) return; const node = businessNodes.value.find((item) => item.node_id === id); if (!node || !canDeleteNode(node)) return; businessNodes.value = businessNodes.value.filter((item) => item.node_id !== id); selectedId.value = null; renumber() }
function renumber() { businessNodes.value.forEach((node, index) => { node.order = index + 1 }) }
function locked(field: string) { return ['appeal_prompt_content', 'appeal_reason_instruction'].includes(field) ? promptLocked.value : workflowLocked.value }
watch(businessNodes, () => {
  pruneInviteSelections()
  if (inviteValidationNodeId.value && invalidInviteNodeId() !== inviteValidationNodeId.value) inviteValidationNodeId.value = null
}, { deep: true })
onMounted(async () => { window.addEventListener('resize', updatePopoverPosition); window.addEventListener('scroll', updatePopoverPosition, true); window.addEventListener('resize', updateAppealPreviewPosition); window.addEventListener('scroll', updateAppealPreviewPosition, true); if (!props.templateId) return; try { const data = await performanceTemplateApi.getWorkflow(props.templateId); workflowLocked.value = (data.usage_summary?.cycle_count || 0) > 0 || data.editable_scope?.workflow === false; promptLocked.value = data.editable_scope?.reference_and_prompt_content === false; if (data.nodes?.length) { originalNodes.value = JSON.parse(JSON.stringify(data.nodes)); data.nodes.forEach(normalizeNode); businessNodes.value = data.nodes; pruneInviteSelections() } } catch { /* API error is surfaced by the shared client interceptor. */ } })
onBeforeUnmount(() => { cancelPopoverClose(); hideAppealPreview(); popoverResizeObserver?.disconnect(); window.removeEventListener('resize', updatePopoverPosition); window.removeEventListener('scroll', updatePopoverPosition, true); window.removeEventListener('resize', updateAppealPreviewPosition); window.removeEventListener('scroll', updateAppealPreviewPosition, true) })
function checkWorkflow() {
  const nodes = businessNodes.value
  const errors: string[] = []
  const resultPredecessors = ['work_summary', 'evaluation', 'calibration', 'result_communication']
  if (!workflowLocked.value && nodes.some((node, index) => node.node_type === 'result_view'
    && !resultPredecessors.includes(nodes[index - 1]?.node_type))) {
    errors.push('「绩效结果查看环节」必须紧接在工作总结型、评估型、校准型或结果沟通环节之后')
  }
  const finalCount = nodes.filter(node => node.include_final_result).length
  if (finalCount === 0) errors.push('请至少指定 1 个最终结果的评估型环节')
  else if (finalCount > 1) errors.push('请且仅请选择一个环节作为最终结果')
  if (!workflowLocked.value) {
    nodes.forEach((node, index) => {
      if (node.node_type === 'reviewer_360_invite' && !nodes.some((later, laterIndex) => laterIndex > index
        && later.node_type === 'evaluation' && later.executor_role_code === ASSESSMENT_ROLE_CODES.REVIEWER_360)) {
        errors.push(`你配置了 360° 邀请型环节（${node.name}），但是该环节后并没有 360° 评估环节（执行人为 360° 评估人的评估型环节），这会造成用户无法进行完整的 360° 评估，请调整`)
      }
    })
  }
  inviteValidationNodeId.value = invalidInviteNodeId()
  if (inviteValidationNodeId.value) errors.push('请选择允许邀请的执行人角色')
  workflowErrors.value = errors
  errorsExpanded.value = true
  return errors.length === 0
}
async function save() {
  if (saving.value) return
  if (!workflowLocked.value) businessNodes.value.forEach(normalizeNode)
  pruneInviteSelections()
  if (!checkWorkflow()) {
    if (inviteValidationNodeId.value) {
      selectedId.value = inviteValidationNodeId.value
      await nextTick()
      document.querySelector('.invite-role-error')?.scrollIntoView({ block: 'nearest' })
    }
    return
  }
  if (!props.templateId) { workflowErrors.value = ['请先保存绩效模板基本信息']; return }
  saving.value = true
  try {
    if (!workflowLocked.value) renumber()
    const nodes = workflowLocked.value ? originalNodes.value.map(original => {
      const edited = businessNodes.value.find(node => node.node_id === original.node_id)
      return edited && !promptLocked.value ? { ...original, appeal_prompt_content: edited.appeal_prompt_content, appeal_reason_instruction: edited.appeal_reason_instruction } : original
    }) : businessNodes.value
    const data = await performanceTemplateApi.updateWorkflow(props.templateId, { nodes })
    originalNodes.value = JSON.parse(JSON.stringify(data.nodes))
    data.nodes.forEach(normalizeNode)
    businessNodes.value = data.nodes
    emit('next')
  } catch (error) {
    const detail = isAxiosError<{ detail?: string | { message?: string } }>(error) ? error.response?.data?.detail : undefined
    workflowErrors.value = [(typeof detail === 'string' ? detail : detail?.message) || '流程设置保存失败，请稍后重试']
    errorsExpanded.value = true
  } finally { saving.value = false }
}
defineExpose({ save })
</script>

<style scoped>

.workflow-page{position:relative;flex:1 1 auto;width:100%;min-width:0;height:100%;background:var(--ui-page-background);color:var(--color-text-primary);font-family:var(--font-sans)}.workflow-body{display:flex;width:100%;height:100%;min-height:0}.workflow-canvas{position:relative;flex:1 1 auto;min-width:0;overflow:auto;background:var(--ui-page-background)}.template-entry{position:absolute;top:var(--spacing-5);left:var(--spacing-5);height:var(--performance-control-height);padding:var(--spacing-1) var(--performance-input-padding-x);border:var(--performance-rule-button-border-width) solid var(--performance-field-border);border-radius:var(--radius-sm);background:var(--color-bg-card);color:var(--color-text-primary);font-size:var(--font-size-md)}.flow-stack{display:flex;flex-direction:column;align-items:center;width:max-content;max-width:100%;min-height:var(--performance-workflow-stack-min-height);margin:0 auto;padding:var(--spacing-8);box-sizing:border-box}.system-node{display:flex;align-items:center;justify-content:center;flex:0 0 var(--spacing-8);width:var(--performance-workflow-system-node-width);height:var(--spacing-8);box-sizing:border-box;border:var(--performance-rule-button-border-width) solid var(--color-line-header);border-radius:calc(2 * var(--spacing-7));background:var(--performance-evaluation-rule-surface);color:var(--color-text-tertiary);font-size:var(--font-size-md);line-height:var(--font-size-md)}.stage-node{position:relative;display:flex;align-items:center;justify-content:center;flex:0 0 var(--performance-workflow-node-height);width:max-content;min-width:0;max-width:100%;height:var(--performance-workflow-node-height);padding:var(--spacing-3) var(--spacing-4);box-sizing:border-box;border:var(--performance-rule-button-border-width) solid var(--performance-content-option-card-border);border-radius:var(--radius-md);background:var(--color-bg-card);color:var(--color-text-primary);cursor:pointer}.stage-node.selected{border-color:var(--color-primary)}.node-icon{display:flex;align-items:center;justify-content:center;flex:0 0 var(--spacing-5);width:var(--spacing-5);height:var(--spacing-5);margin-right:var(--spacing-2);color:var(--color-text-tertiary)}.node-icon svg{display:block;width:var(--spacing-5);height:var(--spacing-5)}.node-copy{display:flex;flex-direction:column;align-items:center;min-width:0;max-width:100%;white-space:nowrap}.node-copy strong{overflow:hidden;max-width:100%;font-size:var(--font-size-md);line-height:var(--performance-settings-help-line-height);font-weight:400}.node-copy small{overflow:hidden;max-width:100%;color:var(--color-text-tertiary);font-size:var(--font-size-xs);line-height:var(--spacing-5)}.delete-node{position:absolute;top:var(--performance-settings-help-line-height);right:calc(-1 * var(--performance-switch-width));width:var(--spacing-6);height:var(--spacing-6);padding:var(--spacing-1);border:0;border-radius:var(--radius-md);background:transparent;color:var(--color-text-tertiary);line-height:var(--spacing-4)}.flow-connector{display:flex;flex:0 0 var(--performance-workflow-connector-height);flex-direction:column;align-items:center;width:var(--spacing-4);height:var(--performance-workflow-connector-height);padding:0;border:0;background:transparent;cursor:pointer}.flow-connector--passive{cursor:default}.flow-connector--passive .flow-line{height:calc(var(--performance-workflow-connector-height) - var(--performance-workflow-connector-tip-height))}.flow-line{width:var(--ui-control-border-width);height:var(--spacing-25);background:var(--color-border)}.add-circle{display:flex;align-items:center;justify-content:center;flex:0 0 var(--spacing-4);width:var(--spacing-4);height:var(--spacing-4);box-sizing:border-box;border:var(--performance-rule-button-border-width) solid var(--color-border);border-radius:var(--radius-pill);background:var(--color-bg-card);color:var(--color-border);font-size:var(--font-size-md);line-height:var(--font-size-md)}.flow-connector.open .add-circle{border-color:var(--color-primary);color:var(--color-primary)}.triangle{width:0;height:0;border-top:var(--performance-workflow-connector-tip-height) solid var(--color-border);border-right:var(--performance-workflow-connector-tip-half-width) solid transparent;border-left:var(--performance-workflow-connector-tip-half-width) solid transparent}.config-panel{flex:0 0 var(--performance-workflow-settings-width);width:var(--performance-workflow-settings-width);overflow:auto;background:var(--color-bg-card);border-left:var(--performance-rule-button-border-width) solid var(--performance-content-option-card-border)}.panel-scroll{padding:var(--spacing-6)}.panel-scroll label,.panel-scroll fieldset{display:block;margin:0 0 var(--spacing-5);border:0;padding:0;font-size:var(--font-size-md);line-height:var(--performance-input-line-height)}.panel-scroll input:not([type=checkbox]):not([type=radio]),.panel-scroll textarea{display:block;width:100%;box-sizing:border-box;margin-top:var(--spacing-2);border:var(--performance-rule-button-border-width) solid var(--performance-field-border);border-radius:var(--radius-sm);padding:var(--spacing-1) var(--performance-input-padding-x);font:inherit}.panel-scroll input:not([type=checkbox]):not([type=radio]){height:var(--performance-control-height)}.panel-scroll textarea{height:var(--performance-workflow-description-height);resize:vertical}.check-row,.radio-row{display:flex!important;align-items:center;gap:var(--spacing-2);margin:var(--spacing-2) 0!important}.empty-panel{display:flex;align-items:center;justify-content:center;height:100%;color:var(--color-text-placeholder)}.stage-popover{position:absolute;top:0;left:0;overflow:visible;width:var(--performance-workflow-menu-width);box-sizing:border-box;z-index:2000}.stage-popover-content{overflow:auto;max-height:inherit;box-sizing:border-box;padding:var(--spacing-3) var(--spacing-4);border:var(--performance-rule-button-border-width) solid var(--performance-content-option-card-border);border-radius:var(--radius-lg);background:var(--color-bg-card);box-shadow:var(--performance-popover-shadow)}.popover-arrow{position:absolute;left:0;width:var(--spacing-2);height:var(--spacing-4);overflow:visible;transform:translate(calc(-100% + var(--ui-control-border-width)),-50%) rotate(180deg);pointer-events:none}.popover-arrow path{fill:var(--color-bg-card);stroke:var(--performance-content-option-card-border);stroke-width:var(--performance-rule-button-border-width)}.popover-title{margin-bottom:var(--spacing-3);color:var(--color-text-tertiary);font-size:var(--font-size-md);line-height:var(--performance-input-line-height)}.popover-stage{display:flex;align-items:center;width:100%;height:var(--performance-workflow-menu-option-height);margin-bottom:var(--spacing-2);padding:var(--spacing-2) var(--spacing-3);box-sizing:border-box;border:var(--performance-rule-button-border-width) solid var(--performance-content-option-card-border);border-radius:var(--radius-sm);background:var(--perf-n-0);color:var(--color-text-primary);font-size:var(--font-size-md);cursor:pointer}.popover-stage:hover,.popover-stage:focus-visible{background:var(--perf-n-100)}.popover-stage:last-child{margin-bottom:0}.popover-icon{display:flex;align-items:center;justify-content:center;flex:0 0 var(--spacing-4);width:var(--spacing-4);height:var(--spacing-4);margin-right:var(--spacing-2);color:var(--color-text-tertiary)}.popover-icon :deep(.stage-icon){width:var(--spacing-4);height:var(--spacing-4)}
 .stage-node{flex-direction:column}.node-title-row{display:flex;justify-content:center;align-items:center;min-width:0;max-width:100%;font-size:var(--font-size-md);font-weight:400;line-height:var(--performance-settings-help-line-height)}.node-title{overflow:hidden;min-width:0;max-width:100%;box-sizing:border-box;text-overflow:ellipsis;white-space:nowrap}.node-executor{overflow:hidden;min-width:0;max-width:100%;box-sizing:border-box;color:var(--color-text-tertiary);font-size:var(--font-size-xs);font-weight:400;line-height:var(--spacing-5);text-align:center;text-overflow:ellipsis;white-space:nowrap}
.panel-title{height:var(--performance-fullscreen-footer-height);padding:var(--spacing-3) var(--spacing-5);box-sizing:border-box;font-family:var(--font-sans);font-size:var(--font-size-lg);font-weight:600;line-height:var(--spacing-6);color:var(--performance-review-collapse-color);border-bottom:var(--performance-rule-button-border-width) solid var(--color-line-divider)}
.config-panel{display:flex;flex-direction:column;overflow:hidden}.panel-scroll{flex:1 1 auto;min-height:0;overflow:auto;scrollbar-width:none}.panel-scroll::-webkit-scrollbar{width:0;height:0}
.stage-node:hover,.stage-node:focus-visible{border-color:var(--color-primary);background:var(--performance-workflow-node-hover);color:var(--color-primary)}.stage-node:hover .node-icon,.stage-node:hover .node-title,.stage-node:focus-visible .node-icon,.stage-node:focus-visible .node-title{color:var(--color-primary)}.delete-node{display:inline-flex;justify-content:center;align-items:center;height:calc(var(--spacing-6) + var(--ui-control-border-width));visibility:hidden;opacity:0;pointer-events:none;transition:color .1s ease-in,background-color .1s ease-in,border-color .1s ease-in,width .2s ease-in}.delete-node::before{position:absolute;top:0;bottom:0;left:calc(-1 * var(--spacing-1));width:var(--spacing-1);content:""}.stage-node:hover .delete-node{visibility:visible;opacity:1;pointer-events:auto}.delete-node:hover,.delete-node:focus-visible{background-color:var(--performance-workflow-delete-hover)}.delete-node svg{display:block;width:var(--spacing-4);height:var(--spacing-4)}
.panel-form > .form-row:nth-of-type(2),.panel-form > .form-row:nth-of-type(3){display:none}.final-result-row{display:flex;align-items:center;gap:var(--spacing-2);color:var(--color-text-primary);font-size:var(--font-size-md);line-height:var(--performance-input-line-height)}.final-result-label{font-weight:600}.panel-form :deep(.performance-switch){flex:0 0 var(--performance-switch-width)}
.evaluation-type-row{display:flex;flex-direction:column;align-items:stretch;gap:var(--spacing-2);width:100%;margin:0 0 var(--spacing-5);box-sizing:border-box}.evaluation-type-row>.font-medium{margin:0;color:var(--performance-heading-color);font:600 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.ud__radio-group{display:flex;flex-flow:column wrap;gap:var(--spacing-2) var(--spacing-6);width:100%;box-sizing:border-box}.panel-scroll .ud__radio__wrapper{position:relative;display:flex;align-items:center;width:100%;height:var(--performance-input-line-height);margin:0!important;box-sizing:border-box;color:var(--color-text-primary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans);cursor:pointer}.ud__radio{position:relative;display:block;flex:0 0 var(--spacing-4);width:var(--spacing-4);height:var(--performance-input-line-height)}.ud__radio__input{position:absolute;top:50%;left:0;z-index:1;width:var(--spacing-4);height:var(--spacing-4);margin:0;opacity:0;transform:translateY(-50%);cursor:pointer}.ud__radio__wallpaper{position:absolute;top:50%;left:0;display:block;width:var(--spacing-4);height:var(--spacing-4);box-sizing:border-box;border:var(--performance-rule-button-border-width) solid var(--color-border);border-radius:var(--radius-pill);background:var(--color-bg-card);transform:translateY(-50%);transition:background var(--duration-base) var(--ease-standard),border var(--duration-base) var(--ease-standard)}.ud__radio__checked-ink{position:absolute;top:50%;left:50%;display:block;width:calc(var(--spacing-1) + var(--performance-required-mark-gap));height:calc(var(--spacing-1) + var(--performance-required-mark-gap));border-radius:var(--radius-pill);background:var(--color-bg-card);opacity:0;transform:translate(-50%,-50%);transition:var(--duration-base) var(--ease-standard)}.ud__radio__wrapper--checked .ud__radio__wallpaper{border-color:var(--color-primary);background:var(--color-primary)}.ud__radio__wrapper--checked .ud__radio__checked-ink{opacity:1}.ud__radio__label-content{display:block;height:var(--performance-input-line-height);margin-left:var(--spacing-2);color:inherit;font:inherit;line-height:var(--performance-input-line-height)}.radio-label-inner{display:flex;align-items:center;height:var(--performance-input-line-height);gap:var(--spacing-1)}.radio-info-icon{display:block;width:var(--font-size-md);height:var(--font-size-md);color:var(--color-text-secondary);font-size:var(--font-size-md);line-height:var(--font-size-md);cursor:default}.radio-info-icon svg{display:block;width:var(--font-size-md);height:var(--font-size-md)}.panel-scroll .ud__radio__wrapper--disable{color:var(--color-border);cursor:not-allowed}.ud__radio__wrapper--disable .ud__radio__input{cursor:not-allowed}.ud__radio__wrapper--disable .ud__radio__wallpaper{border-color:var(--color-border);background:var(--color-surface-disabled);cursor:not-allowed}.ud__radio__wrapper--checked.ud__radio__wrapper--disable .ud__radio__wallpaper{border-color:var(--color-border);background:var(--color-border)}.ud__radio__wrapper--disable .ud__radio__checked-ink{background:var(--color-surface-disabled)}.final-result-switch-anchor{position:relative;display:block;flex:0 0 var(--performance-switch-width);width:var(--performance-switch-width);height:var(--spacing-4)}.final-result-switch-anchor:focus-visible{outline:var(--performance-required-mark-gap) solid var(--color-primary);outline-offset:var(--performance-required-mark-gap);border-radius:var(--radius-pill)}.final-result-switch-anchor{position:relative;display:block;flex:0 0 auto}
.final-result-setting{width:var(--performance-multi-executor-width);max-width:100%}.final-result-setting .final-result-row{width:100%}.final-result-help{width:var(--performance-multi-executor-width);max-width:100%;min-width:0;min-height:0;margin-top:var(--spacing-1);box-sizing:border-box;color:var(--color-text-tertiary);font:400 var(--font-size-md)/var(--spacing-5) var(--font-sans)}
.previous-node-setting{width:var(--performance-multi-executor-width);max-width:100%;margin:0 0 var(--spacing-5);box-sizing:border-box}.invite-executor-setting{width:var(--performance-multi-executor-width);max-width:100%;margin:0 0 var(--spacing-5);box-sizing:border-box}.invite-scope-panel{width:var(--performance-multi-executor-width);height:var(--performance-workflow-invite-scope-height);margin-top:var(--spacing-2);padding:var(--spacing-2) var(--spacing-3);box-sizing:border-box;border-radius:var(--radius-md);background:var(--performance-evaluation-rule-surface);color:var(--color-text-primary)}.invite-scope-panel:has(.invite-role-control){height:var(--performance-workflow-invite-role-height)}.invite-scope-panel--error:has(.invite-role-control){height:var(--performance-workflow-invite-error-height)}.invite-scope-heading{height:var(--performance-input-line-height);margin-bottom:var(--spacing-2);color:var(--color-text-tertiary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.invite-role-control{width:var(--performance-workflow-invite-control-width);height:var(--performance-control-height);margin-top:var(--spacing-1);padding-left:var(--spacing-6);box-sizing:border-box;line-height:var(--performance-input-line-height)}.invite-scope-panel--error .invite-role-control{height:var(--performance-content-option-card-min-height)}.invite-role-error{display:inline;margin:0;padding:0;color:var(--performance-field-error-color);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans);text-align:start}
.calibration-reason-setting{width:var(--performance-workflow-calibration-settings-width);max-width:100%;margin:0 0 var(--spacing-5);box-sizing:border-box}.calibration-reason-setting__help{min-width:0;min-height:0;margin-top:var(--spacing-1);box-sizing:border-box;color:var(--color-text-tertiary);font:400 var(--font-size-md)/var(--spacing-5) var(--font-sans)}.calibration-reason-setting__required{margin-top:var(--spacing-2)}
.appeal-prompt-setting{width:var(--performance-multi-executor-width);max-width:100%;margin:0 0 var(--spacing-5)}.appeal-prompt-label{height:var(--performance-input-line-height);color:var(--performance-heading-color);font:500 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.appeal-prompt-label h4{margin:0;font:inherit}.appeal-prompt-help{width:var(--performance-multi-executor-width);margin-top:calc(-1 * var(--spacing-2));margin-bottom:var(--spacing-3);color:var(--color-text-tertiary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.appeal-prompt-edit{display:flex;align-items:center;justify-content:center;width:var(--performance-multi-executor-width);height:var(--performance-control-height);padding:var(--spacing-1) var(--performance-input-padding-x);box-sizing:border-box;border:var(--performance-rule-button-border-width) solid var(--performance-field-border);border-radius:var(--radius-md);background:var(--color-surface-disabled);color:var(--color-text-primary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans);cursor:pointer}.appeal-prompt-edit:disabled{cursor:not-allowed;opacity:.6}.appeal-edit-icon{display:block;margin-right:var(--spacing-1);line-height:0}.appeal-modal-mask{position:fixed;inset:0;z-index:3000;display:flex;align-items:center;justify-content:center;background:var(--performance-workflow-appeal-mask)}.appeal-modal{display:flex;flex-direction:column;width:var(--performance-dialog-wide-width);box-sizing:border-box;border-radius:var(--radius-lg);background:var(--color-bg-card);color:var(--color-text-primary);box-shadow:var(--performance-workflow-appeal-editor-shadow)}.appeal-modal-header{position:relative;padding:var(--spacing-6) var(--performance-dialog-header-padding-right) var(--spacing-6) var(--spacing-6);font:600 var(--spacing-4)/var(--spacing-6) var(--font-sans)}.appeal-modal-close{position:absolute;top:var(--performance-input-line-height);right:var(--spacing-5);width:var(--performance-switch-width);height:var(--performance-switch-width);padding:var(--spacing-1);border:0;border-radius:var(--radius-md);background:transparent;color:var(--color-text-tertiary);font-size:var(--spacing-5);line-height:var(--spacing-5);cursor:pointer}.appeal-modal-body{position:relative;min-height:var(--performance-workflow-invite-error-height);margin-bottom:var(--spacing-6);padding:0 var(--spacing-6);box-sizing:border-box}.appeal-form-label{display:flex;align-items:baseline;height:calc(var(--spacing-6) - var(--ui-control-border-width));margin-bottom:var(--spacing-2);font:600 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.appeal-form-label span{margin-left:var(--performance-required-mark-gap);color:var(--performance-field-error-color);font-family:SimSun,sans-serif;font-weight:400}.appeal-textarea{display:block;width:calc(var(--performance-dialog-wide-width) - 2 * var(--spacing-6));height:var(--performance-workflow-appeal-textarea-height);max-width:100%;padding:var(--spacing-1) var(--performance-input-padding-x) var(--performance-input-line-height);box-sizing:border-box;resize:none;border:var(--performance-rule-button-border-width) solid var(--color-primary);border-radius:var(--radius-md);background:var(--color-bg-card);color:var(--color-text-primary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}.appeal-count{position:absolute;right:calc(var(--spacing-7) + var(--performance-required-mark-gap));bottom:var(--spacing-2);padding:0 var(--spacing-1);border-radius:var(--radius-sm);background:var(--color-surface-disabled);color:var(--color-text-tertiary);font:500 var(--spacing-3)/calc(var(--spacing-5) - var(--ui-control-border-width)) var(--font-sans)}.appeal-modal-footer{display:flex;flex-direction:row-reverse;flex-wrap:wrap;margin-top:auto;margin-bottom:calc(-1 * var(--spacing-3));padding:0 var(--spacing-6) var(--spacing-6);box-sizing:border-box}.appeal-button{display:flex;align-items:center;justify-content:center;width:var(--performance-button-min-width);height:var(--performance-control-height);margin:0 0 var(--spacing-3) var(--spacing-3);padding:var(--spacing-1) var(--performance-input-padding-x);box-sizing:border-box;border:var(--performance-rule-button-border-width) solid var(--performance-field-border);border-radius:var(--radius-md);background:var(--color-surface-disabled);color:var(--color-text-primary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans);cursor:pointer}.appeal-button--primary{border-color:var(--color-primary-active);background:var(--color-primary-active);color:var(--color-bg-card)}
.appeal-modal-mask{padding:var(--performance-control-height) 0;box-sizing:border-box}.appeal-modal{min-height:var(--performance-workflow-appeal-dialog-min-height);max-height:100%}.appeal-modal-body{position:static;flex:1 1 auto;min-height:var(--performance-manager-standard-body-min-height);overflow:auto}.appeal-button{background:var(--color-bg-card)}.appeal-button--primary{border-color:var(--color-primary);background:var(--color-primary);color:var(--color-bg-card)}
.appeal-prompt-setting{display:flex;flex-direction:column;row-gap:var(--spacing-2);margin-top:var(--spacing-5)}
.appeal-prompt-header{position:relative;width:var(--performance-multi-executor-width);height:var(--performance-input-line-height)}
.appeal-preview-button{position:absolute;top:calc(-1 * var(--performance-required-mark-gap));right:0;z-index:10;width:var(--performance-template-icon-size);height:var(--performance-input-line-height);padding:var(--performance-required-mark-gap) var(--spacing-1);border:0;border-radius:var(--radius-md);background:transparent;color:var(--color-primary);font:400 var(--font-size-md)/var(--performance-button-line-height-small) var(--font-sans);cursor:pointer}
.appeal-preview-button:hover,.appeal-preview-button:focus-visible{background:var(--performance-workflow-appeal-preview-hover)}
.appeal-prompt-control{display:flex;flex-direction:column}
.appeal-prompt-edit{font-size:0}.appeal-prompt-edit::after{content:"编辑提示";font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}
.appeal-preview-popover{position:fixed;z-index:1030;width:calc(var(--performance-dialog-wide-width) * var(--performance-workflow-appeal-preview-scale) + var(--performance-rule-button-border-width) * 2);height:calc(var(--performance-workflow-appeal-preview-height) * var(--performance-workflow-appeal-preview-scale) + var(--performance-rule-button-border-width) * 2);box-sizing:border-box;overflow:hidden;border:0;border-radius:var(--radius-lg);background:transparent;box-shadow:none;pointer-events:auto}
.appeal-preview-modal{width:100%;height:100%;box-sizing:border-box;padding:var(--spacing-6);border:var(--performance-rule-button-border-width) solid var(--performance-content-option-card-border);border-radius:var(--radius-lg);background:var(--color-bg-card);color:var(--color-text-primary);box-shadow:var(--performance-popover-shadow);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}
.appeal-preview-title{font-size:var(--font-size-lg);font-weight:600;line-height:var(--spacing-6)}.appeal-preview-description{margin-top:var(--spacing-2);color:var(--color-text-tertiary)}.appeal-preview-notice{margin-top:var(--spacing-4);padding:var(--spacing-2) var(--spacing-3);border-radius:var(--radius-md);background:var(--ui-page-background);color:var(--color-text-primary)}.appeal-preview-actions{display:flex;flex-direction:row-reverse;gap:var(--spacing-3);margin-top:var(--spacing-5)}.appeal-preview-actions button{width:var(--performance-button-min-width);height:var(--performance-control-height);border:var(--performance-rule-button-border-width) solid var(--performance-field-border);border-radius:var(--radius-md);background:var(--color-bg-card);color:var(--color-text-primary);font:400 var(--font-size-md)/var(--performance-input-line-height) inherit}.appeal-preview-actions button:first-child{border-color:var(--color-primary);background:var(--color-primary);color:var(--color-bg-card)}
.appeal-preview-relative{position:relative;width:var(--performance-dialog-wide-width);height:var(--performance-workflow-appeal-preview-height);min-width:0;min-height:0;box-sizing:border-box;zoom:var(--performance-workflow-appeal-preview-scale);color:var(--color-text-primary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}
.appeal-preview-overlay{position:absolute;top:0;right:0;bottom:0;left:0;z-index:10;width:var(--performance-dialog-wide-width);height:var(--performance-workflow-appeal-preview-height);min-width:0;min-height:0;box-sizing:border-box;color:var(--color-text-primary);pointer-events:auto}
.appeal-preview-relative .appeal-preview-modal{width:var(--performance-dialog-wide-width);height:var(--performance-workflow-appeal-preview-height);min-height:var(--performance-workflow-appeal-preview-height);padding:var(--spacing-6);box-sizing:border-box}
.appeal-preview-relative .appeal-preview-modal{display:flex;flex-direction:column;padding:0;border:0;border-radius:var(--radius-lg);background:var(--color-bg-card);overflow:visible}
.appeal-preview-header{position:relative;width:var(--performance-dialog-wide-width);height:var(--performance-workflow-appeal-preview-header-height);padding:var(--spacing-6);box-sizing:border-box}
.appeal-preview-header .appeal-preview-title{height:var(--spacing-6);color:var(--color-text-primary);font:600 var(--spacing-4)/var(--spacing-6) var(--font-sans)}
.appeal-preview-header .appeal-preview-description{width:calc(var(--performance-dialog-wide-width) - 2 * var(--spacing-6));height:var(--performance-input-line-height);margin-top:var(--spacing-1);color:var(--color-text-tertiary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans);white-space:nowrap}
.appeal-preview-body{width:var(--performance-dialog-wide-width);height:var(--performance-workflow-appeal-preview-body-height);margin:0 0 var(--spacing-6);padding:0 var(--spacing-6);box-sizing:border-box;overflow:auto}
.appeal-preview-notice{display:flex;align-items:flex-start;width:calc(var(--performance-dialog-wide-width) - 2 * var(--spacing-6));height:var(--spacing-8);margin:0 0 var(--spacing-3);padding:var(--performance-prompt-padding-y) 0 var(--performance-prompt-padding-y) var(--spacing-4);box-sizing:border-box;border-radius:var(--radius-md);background:var(--performance-notice-info-background);color:var(--color-text-primary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans);overflow:hidden}
.appeal-preview-notice-icon{display:block;flex:0 0 var(--spacing-4);width:var(--spacing-4);height:var(--spacing-4);margin:var(--performance-prompt-icon-margin-top) var(--spacing-2) 0 0;color:var(--color-primary);font-size:var(--font-size-lg);line-height:0}
.appeal-preview-notice-icon svg{display:block;width:var(--spacing-4);height:var(--spacing-4);border-radius:var(--radius-pill);background:var(--color-primary)}
.appeal-preview-notice-main{display:flex;width:calc(var(--performance-dialog-wide-width) - 3 * var(--spacing-6));height:var(--performance-input-line-height);margin:0 calc(-1 * var(--spacing-4)) 0 0;overflow:hidden;color:var(--color-text-primary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans);white-space:nowrap}
.appeal-preview-textarea{position:relative;display:inline-block;width:calc(var(--performance-dialog-wide-width) - 2 * var(--spacing-6));height:var(--performance-workflow-appeal-preview-textarea-height);min-width:0;box-sizing:border-box;overflow:visible}
.appeal-preview-textarea textarea{display:block;width:calc(var(--performance-dialog-wide-width) - 2 * var(--spacing-6));height:var(--performance-workflow-appeal-preview-textarea-height);min-width:0;min-height:var(--performance-workflow-appeal-preview-textarea-height);max-width:100%;max-height:none;padding:var(--spacing-1) var(--performance-input-padding-x);box-sizing:border-box;resize:vertical;overflow:auto;border:var(--performance-workflow-appeal-preview-border-width) solid var(--performance-field-border);border-radius:var(--radius-md);background:var(--color-bg-card);color:var(--color-text-primary);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans);white-space:pre-wrap;cursor:text}
.appeal-preview-textarea-suffix{display:block}
.appeal-preview-footer{width:var(--performance-dialog-wide-width);height:var(--performance-dialog-header-padding-right);padding:0 var(--spacing-6) var(--spacing-6);box-sizing:border-box}
.appeal-preview-actions{display:flex;flex-direction:row-reverse;width:calc(var(--performance-dialog-wide-width) - 2 * var(--spacing-6));height:calc(var(--performance-control-height) + var(--spacing-3));margin:0 0 calc(-1 * var(--spacing-3));overflow:hidden}
.appeal-preview-actions button{position:relative;width:var(--performance-button-min-width);height:var(--performance-control-height);margin:0 0 var(--spacing-3) var(--spacing-3);padding:var(--spacing-1) var(--performance-input-padding-x);box-sizing:border-box;border:var(--performance-workflow-appeal-preview-border-width) solid var(--color-primary);border-radius:var(--radius-md);background:var(--color-primary);color:var(--color-bg-card);font:400 var(--font-size-md)/var(--performance-input-line-height) var(--font-sans)}
.appeal-preview-actions button:last-child{border-color:var(--performance-field-border);background:var(--color-bg-card);color:var(--color-text-primary)}
.add-circle svg { width: var(--spacing-25); height: var(--spacing-25); }
</style>
