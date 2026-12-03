<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElInputNumber } from 'element-plus'
import type { PerformanceCyclePayload } from '@/api/performance'
import anonymousExample from '@/assets/360-anonymous-example.svg'
import invitationExample from '@/assets/360-invitation-example.svg'
import descriptionShown from '@/assets/360-description-shown.svg'
import descriptionHidden from '@/assets/360-description-hidden.svg'
import UiButton from '../ui/UiButton.vue'
import UiCheckbox from '../ui/UiCheckbox.vue'
import UiSwitch from '../ui/UiSwitch.vue'
import PerformanceDialogShell from './PerformanceDialogShell.vue'
import PerformanceInfoPopover from './PerformanceInfoPopover.vue'
import PerformanceRadioGroup from './PerformanceRadioGroup.vue'
import PerformanceRequiredLabel from './PerformanceRequiredLabel.vue'

const props = withDefaults(defineProps<{ languages: string[]; disabled?: boolean }>(), { disabled: false })
const anonymous = defineModel<NonNullable<PerformanceCyclePayload['anonymous_360_config']>>('anonymous', { required: true })
const invitation = defineModel<NonNullable<PerformanceCyclePayload['invitation_out_of_range_tips_config']>>('invitation', { required: true })
const allowDelete = defineModel<boolean>('allowDelete', { required: true })
const lowLimitEnabled = ref(anonymous.value.anonymous_low_limit > 0)
const previousLowLimit = ref(anonymous.value.anonymous_low_limit || 3)
const error = ref('')
const example = ref<'anonymous' | 'invitation' | null>(null)
const scopeOptions = [
  { value: 'all', label: '对全部查看者匿名' },
  { value: 'reviewee', label: '仅对被评估人匿名' },
]
const descriptionOptions = [
  { value: 'visibleOverLowLimit', label: '显示。如开启了匿名下限，则仅显示人数达到匿名下限的信息。', title: '显示匿名 360 评估人的描述信息（示例）', image: descriptionShown, width: 'var(--performance-cycle-360-shown-popover-width)' },
  { value: 'notVisible', label: '隐藏', title: '隐藏匿名 360 评估人的描述信息（示例）', image: descriptionHidden, width: 'var(--performance-cycle-360-hidden-popover-width)' },
]
const descriptionRadioOptions = descriptionOptions.map(({ value, label }) => ({ value, label }))
const limitInfo = [
  '当 360º 评估人数小于匿名下限时，部分评估信息将隐藏。',
  '例如匿名下限为 3 时：',
  '当被评估人收到少于 3 个 360° 评估时，匿名对象无法看到 360º 评估结果；',
  '当被评估人邀请的 360° 评估人中某些评估关系（如相同上级同事）的评估人少于 3 人时，匿名对象将无法看到此评估关系的信息。',
].join('\n')
watch(() => anonymous.value, value => {
  lowLimitEnabled.value = value.anonymous_low_limit > 0
  previousLowLimit.value = value.anonymous_low_limit || 3
})
watch(() => anonymous.value.anonymous_low_limit, value => {
  if (Number.isInteger(value) && value > 0) previousLowLimit.value = value
})
function toggleLowLimit(enabled: boolean) {
  lowLimitEnabled.value = enabled
  anonymous.value.anonymous_low_limit = enabled ? previousLowLimit.value : 0
}
function validInteger(value: unknown, minimum: number) {
  return typeof value === 'number' && Number.isInteger(value) && value >= minimum && value <= 99
}
function validate() {
  error.value = ''
  if (anonymous.value.enable) {
    if (!['all', 'reviewee'].includes(anonymous.value.anonymous_object)) error.value = '请选择 360° 评估内容的匿名范围'
    else if (!validInteger(anonymous.value.anonymous_low_limit, lowLimitEnabled.value ? 1 : 0)) error.value = lowLimitEnabled.value ? '匿名下限须为 1–99 的整数' : '匿名下限须为 0–99 的整数'
  }
  if (!error.value && invitation.value.enable) {
    if (!validInteger(invitation.value.range_count, 0)) error.value = '邀请提示数量须为 0–99 的整数'
    else for (const language of props.languages) {
      const text = invitation.value.tips[language as 'zh-CN' | 'en-US']?.trim() || ''
      if (!text || text.length > 5000) {
        error.value = `${language === 'en-US' ? '英文' : '中文'}提示内容须为 1–5000 字，不能仅包含空白`
        break
      }
    }
  }
  return error.value
}
defineExpose({ validate })
</script>

<template>
  <section class="cycle-360-settings" aria-label="360° 评估设置">
    <h3>360° 评估设置</h3>
    <div class="cycle-360-option cycle-360-anonymous">
      <UiCheckbox v-model="anonymous.enable" :disabled="disabled">360° 匿名评估</UiCheckbox>
      <p class="cycle-360-description">开启后，指定的角色在查看 360º 评估结果时，仅可见匿名结果<UiButton class="cycle-360-example-link" variant="link" aria-label="查看匿名评估示例" aria-haspopup="dialog" @click="example = 'anonymous'">查看示例</UiButton></p>
      <div v-if="anonymous.enable" class="cycle-360-details">
        <fieldset :disabled="disabled">
          <legend><PerformanceRequiredLabel label="360° 评估内容的匿名范围" /></legend>
          <PerformanceRadioGroup class="cycle-360-radio-group" name="cycle-anonymous-object" aria-label="360° 评估内容的匿名范围" direction="vertical" gap="var(--spacing-2)" :model-value="anonymous.anonymous_object" :options="scopeOptions" :disabled="disabled" @update:model-value="anonymous.anonymous_object = $event as typeof anonymous.anonymous_object" />
        </fieldset>
        <div class="cycle-360-limit">
          <div class="cycle-360-limit-heading"><strong>匿名下限</strong><PerformanceInfoPopover class="cycle-360-info" :content="limitInfo" width="var(--performance-cycle-360-limit-popover-width)" preserve-newlines aria-label="匿名下限说明" /><UiSwitch :model-value="lowLimitEnabled" :disabled="disabled" aria-label="启用匿名下限" @update:model-value="toggleLowLimit" /></div>
          <ElInputNumber v-if="lowLimitEnabled" v-model="anonymous.anonymous_low_limit" :min="1" :max="99" :precision="0" :disabled="disabled" controls-position="right" aria-label="匿名下限人数" />
        </div>
        <fieldset :disabled="disabled">
          <legend><PerformanceRequiredLabel label="查看时，是否显示匿名 360° 评估人的描述信息" /></legend>
          <p class="cycle-360-description">360°评估人的描述信息包含：部门、序列、与被评估人的汇报关系、360°评估人标签、由谁邀请</p>
          <PerformanceRadioGroup class="cycle-360-radio-group" name="cycle-anonymous-description" aria-label="是否显示匿名评估人的描述信息" direction="vertical" gap="var(--spacing-2)" :model-value="anonymous.reviewer_tag_visibility_mode" :options="descriptionRadioOptions" :disabled="disabled" @update:model-value="anonymous.reviewer_tag_visibility_mode = $event as typeof anonymous.reviewer_tag_visibility_mode">
            <template #after-option="{ option }">
              <PerformanceInfoPopover v-for="tip in descriptionOptions.filter(entry => entry.value === option.value)" :key="tip.value" class="cycle-360-info" :content="tip.title" :image="tip.image" :width="tip.width" image-title :aria-label="tip.title" />
            </template>
          </PerformanceRadioGroup>
        </fieldset>
      </div>
    </div>
    <div class="cycle-360-option cycle-360-delete">
      <UiCheckbox v-model="allowDelete" :disabled="disabled">允许删除被评估人的 360° 评估人</UiCheckbox>
      <p class="cycle-360-description">开启后，确认环节指定的上级可在开放时间内删除未提交的非默认 360° 评估人。被评估人在允许再次编辑时仍可删除自己邀请的未提交评估人，不受此开关限制。</p>
    </div>
    <div class="cycle-360-option cycle-360-invitation">
      <UiCheckbox v-model="invitation.enable" :disabled="disabled">向收到过多 360° 邀请的评估人显示提示说明</UiCheckbox>
      <p class="cycle-360-description">当评估邀请数量超过一定量时，可以向 360° 评估人显示提示说明。<UiButton class="cycle-360-example-link" variant="link" aria-label="查看邀请提示示例" aria-haspopup="dialog" @click="example = 'invitation'">查看示例</UiButton></p>
      <div v-if="invitation.enable" class="cycle-360-details cycle-360-invitation-details">
        <label class="cycle-360-field-label" for="cycle-invitation-count"><PerformanceRequiredLabel label="显示条件" /></label>
        <div class="cycle-360-condition">当 360° 评估人收到超过 <ElInputNumber id="cycle-invitation-count" v-model="invitation.range_count" :min="0" :max="99" :precision="0" :disabled="disabled" controls-position="right" aria-label="邀请提示数量" /> 个 360° 邀请时提示</div>
        <div v-for="language in languages" :key="language" class="cycle-360-tip-field">
          <label class="cycle-360-field-label" :for="`cycle-invitation-tip-${language}`"><PerformanceRequiredLabel :label="languages.length > 1 ? `提示内容（${language === 'en-US' ? '英文' : '中文'}）` : '提示内容'" /></label>
          <textarea :id="`cycle-invitation-tip-${language}`" v-model="invitation.tips[language as 'zh-CN' | 'en-US']" :disabled="disabled" maxlength="5000" rows="1" placeholder="请输入" :aria-label="`${language === 'en-US' ? '英文' : '中文'}邀请提示内容`" />
        </div>
      </div>
    </div>
    <p v-if="error" class="cycle-360-error" role="alert">{{ error }}</p>
    <PerformanceDialogShell :model-value="example !== null" :title="example === 'anonymous' ? '功能示例：360º 匿名评估' : '查看示例'" width="var(--performance-dialog-md-width)" dialog-class="performance-dialog--auto-header" @close="example = null">
      <template v-if="example === 'invitation'" #description>“提示说明”将显示在图中蓝色提示区域</template>
      <p v-if="example === 'anonymous'" class="cycle-360-example-description">查看 360º 评估时，评估人信息将对匿名对象隐藏</p>
      <img class="cycle-360-example-image" :src="example === 'anonymous' ? anonymousExample : invitationExample" :alt="example === 'anonymous' ? '匿名评估结果示例' : '邀请过多提示位置示例'" />
      <template #footer><div class="cycle-360-example-actions"><UiButton variant="primary" @click="example = null">知道了</UiButton></div></template>
    </PerformanceDialogShell>
  </section>
</template>

<style scoped>
.cycle-360-settings { margin-top: var(--spacing-4); color: var(--color-text-primary); font: var(--font-size-md)/var(--performance-input-line-height) var(--font-sans); }
h3 { margin: 0 0 var(--spacing-2); font-size: var(--font-size-md); font-weight: var(--font-weight-semibold); }
.cycle-360-option + .cycle-360-option { margin-top: var(--spacing-3); }
.cycle-360-option :deep(.ui-checkbox) { min-height: var(--performance-input-line-height); align-items: flex-start; font-weight: var(--font-weight-normal); }
.cycle-360-option :deep(.ui-checkbox__control) { margin-top: calc((var(--performance-input-line-height) - var(--ui-checkbox-size)) / 2); }
.cycle-360-description { margin: 0; color: var(--performance-text-secondary); font-weight: var(--font-weight-normal); }
.cycle-360-option > .cycle-360-description { margin-left: var(--ui-option-detail-inset); }
.cycle-360-example-link { margin-inline-start: var(--spacing-1); vertical-align: baseline; }
.cycle-360-details { margin: var(--spacing-2) 0 0 var(--ui-option-detail-inset); padding: var(--ui-option-detail-padding); border-radius: var(--radius-lg); background: var(--perf-n-100); }
fieldset { min-width: 0; margin: 0; padding: 0; border: 0; }
legend, .cycle-360-field-label { display: block; width: 100%; margin-bottom: var(--spacing-1); padding: 0; font-weight: var(--font-weight-semibold); }
.cycle-360-radio-group { margin-top: var(--spacing-1); }
.cycle-360-radio-group :deep(.performance-radio-option) { flex: 0 1 auto; min-width: 0; height: auto; }
.cycle-360-radio-group :deep(.radio-label) { white-space: normal; }
.cycle-360-info :deep(.performance-info-popover__anchor) { cursor: pointer; }
.cycle-360-limit { margin: var(--spacing-5) 0 var(--spacing-4); }
.cycle-360-limit-heading { display: flex; align-items: center; gap: var(--spacing-2); margin-bottom: var(--spacing-2); }
.cycle-360-limit :deep(.el-input-number) { width: var(--performance-cycle-360-limit-input-width); }
.cycle-360-condition { display: flex; flex-wrap: wrap; align-items: center; gap: var(--spacing-2); }
.cycle-360-condition :deep(.el-input-number) { width: var(--performance-cycle-360-invitation-input-width); }
.cycle-360-settings :deep(.el-input-number .el-input__inner) { text-align: left; }
.cycle-360-tip-field { margin-top: var(--spacing-3); }
textarea { display: block; width: 100%; min-height: var(--performance-control-height); padding: var(--performance-input-padding-y) var(--performance-input-padding-x); box-sizing: border-box; resize: vertical; border: var(--ui-control-border-width) solid var(--color-line-control); border-radius: var(--radius-md); background: var(--color-bg-card); color: var(--color-text-primary); font: inherit; }
textarea:focus-visible { outline: var(--ui-control-border-width) solid var(--color-primary); border-color: var(--color-primary); }
.cycle-360-error { margin: var(--performance-field-error-gap) 0 0; color: var(--performance-field-error-color); }
.cycle-360-example-description { margin: 0 0 var(--spacing-2); }
.cycle-360-example-image { display: block; width: 100%; height: auto; }
.cycle-360-example-actions { display: flex; justify-content: flex-end; }
</style>
