<script setup lang="ts">
/**
 * OKR 参考内容面板（内容设置「配置参考内容 → 更多参考内容 → OKR」）。
 *
 * 100% 按 REA 飞书绩效 DOM 实测参数还原（rea-extract/out/probe-okr*.json）：
 *   卡片：白底 r8、padding 16/20、无边框无阴影；头部行高 32
 *   标题 16/24 600｜周期选择器 216×32（32 + 152 + 32，边框 #d0d3d4，r6）｜OKR 详情按钮 100.5×32
 *   内容区：距头部 16，灰块 #f8f9fa r8 padding 8/12/12
 *     O 行：tag 20 高 r32 #4e83fd / 文案 14/22 600；右侧 进度、权重 两列各 70（表头 12/24 600 #8f959e）
 *     KR 行：border-top 1px #dee0e3，padding 8/0；tag 18 高 #f0f4ff；右侧 250 = 进度列 180 + 权重列 70
 *       进度列：百分比 12/20 #245bdb + 状态胶囊 16 高，进度条 180×4 r100（轨道 #eff0f1、填充 #3370ff），0%/100% 12/20 #646a73
 *
 * 三种状态共用一套结构：有数据 / placeholder（模板预览骨架）/ 空态。
 */
import { computed, ref, watch } from 'vue'
import UiButton from '../ui/UiButton.vue'
import type { PerformanceOkrObjective, PerformanceOkrStatus, PerformanceOkrView } from '@/api/performance'
import PerformanceOkrMentionText from './PerformanceOkrMentionText.vue'

const props = withDefaults(defineProps<{
  okr?: PerformanceOkrView | null
  okrs?: PerformanceOkrView[]
  error?: string | null
  title?: string
  placeholder?: boolean
  taskId?: number | string
}>(), {
  okr: null,
  okrs: () => [],
  title: 'OKR 内容',
  placeholder: false,
})

const emit = defineEmits<{ retry: [] }>()

const STATUS_LABEL: Record<string, string> = {
  normal: '正常',
  risk: '有风险',
  extended: '已延期',
  unset: '未更新',
}

const PLACEHOLDER_TEXT = '展示内容以实际数据为准'

const periods = computed(() => props.okrs.length ? props.okrs : props.okr ? [props.okr] : [])
const selectedPeriod = ref(0)
watch(() => [props.okr, props.okrs], () => {
  const index = periods.value.findIndex(item => props.okr?.okr_id ? item.okr_id === props.okr.okr_id : item.period_id && item.period_id === props.okr?.period_id)
  selectedPeriod.value = Math.max(0, index)
}, { immediate: true })
const selectedOkr = computed(() => periods.value[selectedPeriod.value] || null)
const periodLabel = computed(() => selectedOkr.value?.period_label || (props.placeholder ? `${new Date().getFullYear()} 年度 OKR` : ''))
const objectives = computed<PerformanceOkrObjective[]>(() => selectedOkr.value?.objectives || [])
const isEmpty = computed(() => objectives.value.length === 0)

/** 占位骨架：1 个 O + 2 个 KR（与 REA 模板预览一致：O 进度暂无、权重 100%；KR 进度 100%、权重 50.0%、状态正常） */
const placeholderObjectives = computed<PerformanceOkrObjective[]>(() => [
  {
    id: 'placeholder-o1',
    content: PLACEHOLDER_TEXT,
    weight: 100,
    percent: null,
    status: null,
    key_results: ['1', '2'].map(suffix => ({
      id: `placeholder-kr-${suffix}`,
      content: PLACEHOLDER_TEXT,
      weight: 50,
      percent: 100,
      status: 'normal',
    })),
  } as PerformanceOkrObjective,
])

const displayObjectives = computed(() => (isEmpty.value && props.placeholder ? placeholderObjectives.value : objectives.value))

function statusLabel(status?: PerformanceOkrStatus | null) {
  if (!status) return ''
  return STATUS_LABEL[status] || status
}

function formatPercent(value?: number | null) {
  return typeof value === 'number' ? `${Math.round(value * 10) / 10}%` : ''
}

function formatWeight(value?: number | null) {
  if (typeof value !== 'number') return '-'
  return Number.isInteger(value) ? `${value}%` : `${value.toFixed(1)}%`
}

/** KR 权重按一位小数展示（与 REA 一致：50.0%），O 权重为整数（100%） */
function formatKrWeight(value?: number | null) {
  return typeof value === 'number' ? `${value.toFixed(1)}%` : '-'
}

function barStyle(status?: PerformanceOkrStatus | null, percent?: number | null) {
  const width = typeof percent === 'number' ? Math.max(0, Math.min(100, percent)) : 0
  return { width: `${width}%`, background: barColor(status) }
}

function barColor(status?: PerformanceOkrStatus | null) {
  if (status === 'risk') return 'var(--color-text-danger-strong)'
  if (status === 'extended') return 'var(--color-text-warning-strong)'
  if (status === 'unset') return 'var(--performance-button-link-disabled-color)'
  return 'var(--color-primary)'
}
</script>

<template>
  <div class="okr-card">
    <div class="okr-card__head">
      <span class="okr-card__title">{{ title }}</span>
      <span v-if="placeholder || periods.length" class="okr-period">
        <button type="button" aria-label="上一个OKR周期" :disabled="placeholder || selectedPeriod === 0" class="okr-period__cursor okr-period__cursor--prev" @click="selectedPeriod--">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none"><path d="M16.293 2.293a1 1 0 0 1 0 1.414L8 12l8.293 8.293a1 1 0 0 1-1.414 1.414l-8.293-8.293a2 2 0 0 1 0-2.828l8.293-8.293a1 1 0 0 1 1.414 0Z" fill="currentColor"/></svg>
        </button>
        <span class="okr-period__label"><span>{{ periodLabel }}</span><select v-if="periods.length && !placeholder" v-model="selectedPeriod" class="okr-period__select" aria-label="选择OKR周期"><option v-for="(period, index) in periods" :key="period.okr_id || index" :value="index">{{ period.period_label }}</option></select></span>
        <!-- 右按钮与 REA DOM 同构：自身仍是「左圆角 + 无右边框」，靠整体 rotate(180deg) 翻到右侧。
             千万不能先把边框 / 圆角手动镜像再旋转——两次镜像会互相抵消，边框跑到错误一侧。 -->
        <button type="button" aria-label="下一个OKR周期" :disabled="placeholder || selectedPeriod >= periods.length - 1" class="okr-period__cursor okr-period__cursor--next" @click="selectedPeriod++">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none"><path d="M16.293 2.293a1 1 0 0 1 0 1.414L8 12l8.293 8.293a1 1 0 0 1-1.414 1.414l-8.293-8.293a2 2 0 0 1 0-2.828l8.293-8.293a1 1 0 0 1 1.414 0Z" fill="currentColor"/></svg>
        </button>
      </span>
      <button type="button" class="okr-detail" tabindex="-1">
        <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true"><path d="M7 0a7 7 0 1 0 0 14A7 7 0 0 0 7 0Zm2.707 7A2.71 2.71 0 0 1 7 9.707 2.71 2.71 0 0 1 4.293 7 2.71 2.71 0 0 1 7 4.293 2.71 2.71 0 0 1 9.707 7ZM7 1.352C4.362 2.912 3.39 5.114 3.3 5.33a4.057 4.057 0 0 0-.046 3.237A9.435 9.435 0 0 1 1.36 6.99l-.008.007A5.654 5.654 0 0 1 7 1.352ZM1.8 9.204c2.31 1.74 4.47 1.855 5.002 1.855l.096-.001H7c1.493 0 2.8-.81 3.505-2.013a8.57 8.57 0 0 1-.199 1.29 5.653 5.653 0 0 1-9.014-.685 8.63 8.63 0 0 1 .508-.446Z" fill="#3370ff"/></svg>
        OKR 详情
      </button>
    </div>

    <div v-if="isEmpty && !placeholder" class="okr-empty">
      <span class="okr-empty__image" aria-hidden="true">
        <svg width="120" height="120" viewBox="0 0 120 120" fill="none"><circle cx="60" cy="60" r="44" fill="#f2f3f5"/><rect x="36" y="46" width="48" height="5" rx="2.5" fill="#e0e2e6"/><rect x="36" y="58" width="40" height="5" rx="2.5" fill="#e9ebee"/><rect x="36" y="70" width="30" height="5" rx="2.5" fill="#e9ebee"/><circle cx="86" cy="86" r="14" fill="#eff0f1"/><path d="M86 80v7m0 5v.5" stroke="#c9cdd4" stroke-width="2.4" stroke-linecap="round"/></svg>
      </span>
      <p v-if="error" class="okr-empty__desc" role="status">
        {{ error === 'session_required' ? '请从飞书重新进入创梦绩效后查看 OKR' : 'OKR 加载失败' }}
        <UiButton variant="link" @click="emit('retry')">重试</UiButton>
      </p>
      <p v-else class="okr-empty__desc">暂无 OKR 内容</p>
    </div>

    <div v-else class="okr-body">
      <div v-for="(objective, index) in displayObjectives" :key="objective.id || index" class="okr-subsection">
        <div class="okr-objective">
          <div class="okr-objective__left">
            <span class="okr-objective__tag"><span>O&nbsp;{{ index + 1 }}</span></span>
            <span class="okr-objective__text"><PerformanceOkrMentionText v-if="!placeholder && objective.content_parts?.length" :content="objective.content" :parts="objective.content_parts" :task-id="taskId" /><template v-else>{{ objective.content }}</template></span>
          </div>
          <div class="okr-o-metrics">
            <div class="okr-o-col">
              <div class="okr-o-col__label">进度</div>
              <div class="okr-o-col__value">
                <span v-if="typeof objective.percent === 'number'">{{ formatPercent(objective.percent) }}</span>
                <span v-else class="okr-pending">暂无</span>
              </div>
            </div>
            <div class="okr-o-col">
              <div class="okr-o-col__label">权重</div>
              <div class="okr-o-col__value">{{ formatWeight(objective.weight) }}</div>
            </div>
          </div>
        </div>

        <div v-for="(kr, krIndex) in objective.key_results" :key="kr.id || krIndex" class="okr-kr">
          <div class="okr-kr__main">
            <span class="okr-kr__tag"><span>KR&nbsp;{{ krIndex + 1 }}</span></span>
            <span class="okr-kr__text"><PerformanceOkrMentionText v-if="!placeholder && kr.content_parts?.length" :content="kr.content" :parts="kr.content_parts" :task-id="taskId" /><template v-else>{{ kr.content }}</template></span>
          </div>
          <div class="okr-kr__metrics">
            <div class="okr-kr__col">
              <div class="okr-kr__status">
                <span class="okr-kr__percent">{{ formatPercent(kr.percent) }}</span>
                <span v-if="statusLabel(kr.status)" class="okr-kr__badge" :class="`okr-kr__badge--${kr.status}`">{{ statusLabel(kr.status) }}</span>
              </div>
              <div class="okr-progress" aria-hidden="true"><span class="okr-progress__bar" :style="barStyle(kr.status, kr.percent)"></span></div>
              <div class="okr-kr__range"><span>0%</span><span>100%</span></div>
            </div>
            <div class="okr-kr__weight">{{ formatKrWeight(kr.weight) }}</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 卡片：白底 r8、padding 16/20、无边框无阴影（实测 box-shadow: none） */
.okr-card { padding: var(--spacing-4) var(--spacing-5); border-radius: var(--radius-lg); background: var(--color-surface-card); }

/* 头部行 32：标题 16/24 600；周期选择器 216×32；详情按钮 100.5×32
   REA 实测：头部是 flex，宽度不足时周期选择器整体收缩、文本省略，不允许换行。 */
.okr-card__head { display: flex; align-items: center; min-width: 0; height: var(--performance-control-height); }
.okr-card__title { flex: none; margin-right: auto; font-size: var(--font-size-lg); font-weight: var(--font-weight-semibold); line-height: var(--performance-header-title-line-height); color: var(--color-text-primary); white-space: nowrap; }
.okr-period { display: flex; flex: 0 1 var(--performance-reference-okr-period-width); width: var(--performance-reference-okr-period-width); min-width: 0; height: var(--performance-control-height); margin-right: var(--spacing-25); border-radius: var(--radius-sm); }
/* 左右按钮同构（REA 实测两层完全相同）：只有 top/left/bottom 三条边，无右边框，圆角在左上/左下；
   右按钮靠 rotate(180deg) 翻到右侧，边框与圆角随之镜像到正确的方向。 */
.okr-period__cursor { display: flex; align-items: center; justify-content: center; flex: none; width: var(--performance-control-height); height: var(--performance-control-height); box-sizing: border-box; border: var(--performance-rule-button-border-width) solid var(--performance-control-border); border-right: 0; border-radius: var(--radius-md) 0 0 var(--radius-md); background: var(--color-surface-card); color: var(--performance-button-link-disabled-color); }
.okr-period__cursor:not(:disabled) { color: var(--color-text-primary); cursor: pointer; }
.okr-period__cursor:focus-visible, .okr-period__label:focus-within { outline: var(--ui-page-header-focus-width) solid var(--color-primary); outline-offset: calc(-1 * var(--ui-page-header-focus-width)); }
.okr-period__label { position: relative; }
.okr-period__select { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.okr-period__cursor--next { transform: rotate(180deg); }
.okr-period__label { flex: 1 1 auto; width: auto; min-width: 0; height: var(--performance-control-height); box-sizing: border-box; padding: 0 var(--spacing-3); border: var(--performance-rule-button-border-width) solid var(--performance-control-border); background: var(--color-surface-card); font-size: var(--font-size-md); line-height: var(--performance-control-height); color: var(--color-text-primary); text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.okr-detail { display: inline-flex; align-items: center; flex: none; gap: var(--spacing-1); height: var(--performance-control-height); padding: var(--spacing-1) var(--performance-button-padding-x); box-sizing: border-box; border: var(--performance-rule-button-border-width) solid var(--performance-control-border); border-radius: var(--radius-md); background: var(--color-surface-card); font-family: inherit; font-feature-settings: normal; font-variant-numeric: normal; font-size: var(--font-size-md); line-height: var(--performance-item-title-line-height); color: var(--color-text-primary); white-space: nowrap; cursor: pointer; }

/* 空态 */
.okr-empty { display: flex; flex-direction: column; align-items: center; padding: var(--spacing-6) 0 var(--spacing-2); }
.okr-empty__image { display: block; width: var(--performance-calibration-empty-size); height: var(--performance-calibration-empty-size); }
.okr-empty__desc { margin: var(--spacing-4) 0 0; font-size: var(--font-size-md); line-height: var(--performance-item-title-line-height); color: var(--performance-text-secondary); }

/* 内容区：距头部 16 */
.okr-body { display: flow-root; margin-top: var(--spacing-4); }
/* 灰块：8 上留白 + px12 pb12（实测 #f8f9fa r8） */
.okr-subsection { margin-bottom: var(--spacing-2); padding: var(--spacing-2) var(--spacing-3) var(--spacing-3); border-radius: var(--radius-lg); background: var(--perf-n-50); }

/* O 行：左侧 padding-top 16（文案 14/22 600），右侧 两列各 70 */
.okr-objective { display: flex; align-items: flex-start; margin-bottom: var(--spacing-3); }
.okr-objective__left { display: flex; flex: 1; min-width: 0; padding-top: var(--spacing-4); margin-right: var(--ui-tag-padding-x); }
.okr-objective__tag { display: inline-flex; align-items: center; justify-content: center; height: var(--ui-tag-small-height); padding: 0 var(--spacing-2); box-sizing: border-box; margin: var(--spacing-1) var(--spacing-2) 0 0; flex: none; border-radius: var(--radius-2xl); background: var(--performance-reference-okr-tag-background); color: var(--color-surface-card); font-size: var(--font-size-md); font-weight: var(--font-weight-semibold); line-height: var(--performance-header-title-line-height); }
.okr-objective__text { margin-top: var(--performance-content-label-gap); font-size: var(--font-size-md); font-weight: var(--font-weight-semibold); line-height: var(--performance-item-title-line-height); color: var(--color-text-primary); overflow-wrap: anywhere; }
.okr-o-metrics { display: flex; width: calc(2 * var(--performance-reference-okr-weight-width)); flex: none; }
.okr-o-col { width: var(--performance-reference-okr-weight-width); text-align: right; }
.okr-o-col__label { font-size: var(--font-size-xs); font-weight: var(--font-weight-semibold); line-height: var(--performance-header-title-line-height); color: var(--color-text-placeholder); }
.okr-o-col__value { height: var(--performance-header-title-line-height); margin-top: var(--spacing-2); font-size: var(--font-size-xs); line-height: var(--performance-header-title-line-height); color: var(--color-text-primary); }
.okr-pending { display: inline-block; height: var(--performance-count-badge-height); padding: 0 var(--spacing-1); box-sizing: border-box; border-radius: var(--radius-sm); background: var(--performance-reference-okr-empty-background); color: var(--performance-text-secondary); font-size: var(--font-size-xs); line-height: var(--performance-count-badge-height); }

/* KR 行：border-top 1px #dee0e3，padding 8/0；左文 14/22，右 250（180 + 70） */
.okr-kr { display: flex; align-items: flex-start; padding: var(--spacing-2) 0; border-top: var(--performance-rule-button-border-width) solid var(--perf-n-300); line-height: var(--performance-item-title-line-height); }
.okr-kr:last-child { padding-bottom: 0; }
.okr-kr__main { display: flex; flex: 1; min-width: 0; margin-right: var(--spacing-5); }
.okr-kr__tag { display: inline-flex; align-items: center; justify-content: center; min-width: var(--performance-control-height); height: var(--performance-button-line-height-small); padding: 0 var(--spacing-1); box-sizing: border-box; margin: var(--performance-required-mark-gap) var(--spacing-2) 0 0; flex: none; border-radius: var(--radius-2xl); background: var(--performance-notice-info-background); color: var(--color-primary); font-size: var(--font-size-xs); font-weight: var(--font-weight-normal); line-height: var(--performance-item-title-line-height); }
.okr-kr__text { font-size: var(--font-size-md); font-weight: var(--font-weight-normal); line-height: var(--performance-item-title-line-height); color: var(--color-text-primary); overflow-wrap: anywhere; }
.okr-kr__metrics { display: flex; width: calc(var(--performance-reference-okr-progress-width) + var(--performance-reference-okr-weight-width)); flex: none; }
.okr-kr__col { width: var(--performance-reference-okr-progress-width); }
.okr-kr__status { display: flex; align-items: center; justify-content: space-between; height: var(--ui-tag-small-height); }
.okr-kr__percent { font-size: var(--font-size-xs); line-height: var(--ui-tag-small-height); color: var(--color-primary-active); white-space: nowrap; }
.okr-kr__badge { display: inline-block; height: var(--performance-count-badge-height); padding: 0 var(--spacing-1); box-sizing: border-box; border-radius: var(--radius-sm); background: var(--performance-reference-okr-normal-background); color: var(--color-primary-active); font-size: var(--font-size-xs); line-height: var(--performance-count-badge-height); white-space: nowrap; }
.okr-kr__badge--risk { background: var(--ui-tag-danger-background); color: var(--color-danger); }
.okr-kr__badge--extended { background: var(--performance-reference-okr-extended-background); color: var(--performance-reference-okr-extended-text); }
.okr-kr__badge--unset { background: var(--performance-reference-okr-empty-background); color: var(--performance-text-secondary); }
.okr-progress { height: var(--spacing-1); margin-top: var(--spacing-1); border-radius: var(--radius-pill); background: var(--color-surface-disabled); overflow: hidden; }
.okr-progress__bar { display: block; height: 100%; border-radius: var(--radius-pill); background: var(--color-primary); }
.okr-kr__range { display: flex; justify-content: space-between; margin-top: var(--spacing-1); font-size: var(--font-size-xs); line-height: var(--ui-tag-small-height); color: var(--performance-text-secondary); }
.okr-kr__weight { width: var(--performance-reference-okr-weight-width); flex: none; align-self: center; text-align: right; font-size: var(--font-size-xs); line-height: var(--performance-item-title-line-height); color: var(--color-text-primary); }
</style>
