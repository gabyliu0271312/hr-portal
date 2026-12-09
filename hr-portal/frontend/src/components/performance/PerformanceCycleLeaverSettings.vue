<template>
  <div class="leaver-settings">
    <div class="leaver-toggle">
      <label for="leaver-enabled">离职人员可在本周期成为被评估人</label>
      <UiSwitch id="leaver-enabled" v-model="enabled" :disabled="!rangeEditable" />
    </div>
    <p class="leaver-description">开启后，离职人员也可在本周期项目中被圈选为被评估人</p>
    <PerformanceDisabledReason v-if="!rangeEditable" disabled :reason="reason">
      <span class="leaver-description">{{ reason }}</span>
    </PerformanceDisabledReason>

    <template v-if="enabled">
      <p class="leaver-title">在本周期锁定的人员和部门信息中，以下时间范围内离职的人员可在项目里被圈选为被评估人。</p>
      <p id="leaver-range-description" class="leaver-description leaver-range-description">本周期备份的人员数据中，仅此时间范围内离职的人员可在项目中参与考核</p>
      <PerformanceDateRangePicker
        v-model="range"
        editable
        start-id="leaver-start"
        end-id="leaver-end"
        start-placeholder="开始时间"
        end-placeholder="截止时间"
        aria-label="离职日期范围"
        :disabled="!rangeEditable"
        :invalid="Boolean(startError || endError || rangeError)"
        :described-by="describedBy"
      />
      <small v-if="startError" id="leaver-start-error" class="leaver-error" role="alert">{{ startError }}</small>
      <small v-if="endError" id="leaver-end-error" class="leaver-error" role="alert">{{ endError }}</small>
      <small v-if="rangeError" id="leaver-date-error" class="leaver-error" role="alert">离职人员参评日期范围不合法</small>
      <p class="leaver-title leaver-mode-title">离职人员参评方式</p>
      <PerformanceRadioGroup
        v-model="mode"
        class="leaver-modes"
        :options="options"
        direction="vertical"
        gap="var(--spacing-2)"
        info-width="var(--performance-cycle-leaver-popover-width)"
        aria-label="离职人员参评方式"
      />
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import leaverReportExample from '@/assets/cycle-leaver-report-example.png'
import UiSwitch from '@/components/ui/UiSwitch.vue'
import PerformanceDateRangePicker from './PerformanceDateRangePicker.vue'
import PerformanceDisabledReason from './PerformanceDisabledReason.vue'
import PerformanceRadioGroup from './PerformanceRadioGroup.vue'

const props = defineProps<{ rangeEditable: boolean; disabledReason?: string | null; startError?: string; endError?: string; rangeError?: boolean }>()
const enabled = defineModel<boolean>('enabled', { required: true })
const range = defineModel<string[]>('range', { required: true })
const mode = defineModel<string>('mode', { required: true })
const reason = computed(() => props.disabledReason || '绩效环节已开始，不能修改离职人员参评范围')
const describedBy = computed(() => ['leaver-range-description', props.startError && 'leaver-start-error', props.endError && 'leaver-end-error', props.rangeError && 'leaver-date-error'].filter(Boolean).join(' '))
const options = [
  { value: 'CREATE_TASK', label: '生成评估任务，并纳入报表统计', info: '与在职人员保持一致：按所在项目流程生成评估任务，绩效结果纳入报表统计' },
  {
    value: 'REPORT_ONLY',
    label: '不生成评估任务，仅纳入报表统计',
    info: '无需生成评估任务，可配置以离职原因或自定义离职人群作为独立分类参与报表统计。报表示例如图：',
    image: leaverReportExample,
    imageInset: true,
    imageAlt: '报表示例：主动离职、被动离职及 C、B、A 档位的人数占比',
    infoWidth: 'var(--performance-popover-width)',
  },
]
</script>

<style scoped>
.leaver-settings { color: var(--color-text-primary); font-size: var(--font-size-md); line-height: var(--performance-input-line-height); }
.leaver-toggle { display: flex; align-items: center; gap: var(--spacing-2); font-weight: var(--font-weight-semibold); }
.leaver-description { margin: 0; color: var(--performance-text-secondary); }
.leaver-title { margin: var(--spacing-5) 0 0; font-weight: var(--font-weight-semibold); }
.leaver-range-description { margin-bottom: var(--spacing-2); }
.leaver-error { display: block; margin-top: var(--performance-field-error-gap); color: var(--performance-field-error-color); font-size: var(--performance-field-error-font-size); line-height: var(--performance-field-error-line-height); }
.leaver-mode-title { margin-bottom: var(--spacing-2); }
.leaver-modes { --performance-radio-info-gap: var(--spacing-1); }
.leaver-modes :deep(.performance-radio-option) { min-height: var(--performance-input-line-height); }
</style>
