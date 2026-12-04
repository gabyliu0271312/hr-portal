<template>
  <div v-if="(completion || tips?.enabled) && groups.length" class="performance-distribution-tips" :class="{ 'performance-distribution-tips--completion': completion }" :aria-label="completion ? '不符合的分布规则' : '绩效结果强制建议分布提示'">
    <div v-if="!completion" class="distribution-tips__head">
      <span class="distribution-tips__title">绩效结果强制 / 建议分布</span>
      <button type="button" class="distribution-tips__toggle" :aria-expanded="expanded" @click="expanded = !expanded">
        {{ expanded ? '收起全部' : '展开全部' }}
        <svg class="distribution-tips__toggle-icon" :class="{ 'distribution-tips__toggle-icon--down': !expanded }" width="1em" height="1em" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
          <path d="m20.385 16.914.707-.707a1 1 0 0 0 0-1.414l-7.778-7.778a2 2 0 0 0-2.829 0l-7.778 7.778a1 1 0 0 0 0 1.414l.707.707a1 1 0 0 0 1.414 0l7.071-7.07 7.071 7.07a1 1 0 0 0 1.415 0Z" fill="currentColor"></path>
        </svg>
      </button>
    </div>
    <template v-if="expanded">
      <section v-for="group in groups" :key="group.key" class="distribution-tips__group">
        <h3 v-if="completion" class="distribution-tips__rule-heading">{{ group.label }}：校准范围内全部人员需满足</h3>
        <h3 v-else class="distribution-tips__group-title">{{ group.label }}</h3>
        <div v-for="(rule, ruleIndex) in group.rules" :key="ruleIndex" class="distribution-tips__rule">
          <p v-if="!completion" class="distribution-tips__rule-heading">{{ rule.assessment_label }}：校准范围内全部人员需满足</p>
          <div v-for="(condition, conditionIndex) in rule.conditions" :key="conditionIndex" class="distribution-tips__condition">
            <span v-if="!completion" class="distribution-tips__status-tag" :class="!condition.violated ? 'distribution-tips__status-tag--success' : group.control_mode === 'HARD' ? 'distribution-tips__status-tag--error' : 'distribution-tips__status-tag--warning'">{{ condition.violated ? '不符合' : '已符合' }}</span>
            <div class="distribution-tips__rule-body">
              <span v-if="completion && condition.warning" class="distribution-tips__status-tag distribution-tips__completion-label" :class="condition.warning === 'HARD' ? 'distribution-tips__status-tag--error' : 'distribution-tips__status-tag--warning'">{{ condition.warning === 'HARD' ? '不符合强制分布' : '不符合建议分布' }}</span>
              <p class="distribution-tips__rule-line">
                <span class="distribution-tips__rule-formula">{{ condition.formula }}</span>：
                <span class="distribution-tips__rule-state">{{ condition.needLabel }}，当前 {{ condition.current_people }} 人</span>
                <span v-if="condition.diffAction">，{{ condition.diffAction }}<span class="distribution-tips__diff" :class="condition.diffClass">{{ condition.diffCount }}</span>{{ completion ? ' 人' : '人' }}</span>
              </p>
            </div>
          </div>
        </div>
      </section>
      <p v-if="!completion" class="distribution-tips__note">说明：当基于比例计算所得的人数为小数时，会采用【{{ roundingLabel }}】的方式取整。</p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { PerformanceDistributionTips } from '@/api/performance'

const props = defineProps<{ tips: PerformanceDistributionTips | null; completion?: boolean }>()

const expanded = ref(true)
watch(() => props.tips, () => { expanded.value = true })

const operatorLabels: Record<string, string> = { EQ: '等于', LT: '小于', LTE: '小于等于', GT: '大于', GTE: '大于等于' }
const formulaSymbols: Record<string, string> = { EQ: '=', LT: '<', LTE: '≤', GT: '>', GTE: '≥' }
const thresholdLabels: Record<string, string> = { EQ: '需', LT: '最多需', LTE: '最多需', GT: '最少需', GTE: '最少需' }
const roundingLabels: Record<string, string> = { ROUND: '四舍五入', CEIL: '向上取整', FLOOR: '向下取整', NONE: '不强制取整' }

const roundingLabel = computed(() => {
  const rounding = props.tips?.rules?.[0]?.conditions?.[0]?.rounding || 'ROUND'
  return roundingLabels[rounding] || rounding
})

interface TipCondition {
  warning?: 'HARD' | 'SOFT'
  violated: boolean
  formula: string
  needLabel: string
  current_people: number
  diffAction: string
  diffCount: string
  diffClass: 'distribution-tips__diff--error' | 'distribution-tips__diff--warning' | ''
}

interface TipRule {
  assessment_label: string
  conditions: TipCondition[]
}

interface TipGroup {
  key: string
  control_mode?: 'HARD' | 'SOFT'
  label: string
  rules: TipRule[]
}

const groups = computed<TipGroup[]>(() => {
  const tips = props.tips
  if (!tips?.rules?.length) return []
  const groups = new Map<string, TipGroup>(props.completion ? [] : [
    ['HARD', { key: 'HARD', control_mode: 'HARD', label: '强制分布', rules: [] }],
    ['SOFT', { key: 'SOFT', control_mode: 'SOFT', label: '建议分布', rules: [] }],
  ])
  for (const rule of tips.rules) {
    const rulesByMode = new Map<string, TipRule>()
    for (const condition of rule.conditions) {
      const mode = condition.control_mode
      if ((mode !== 'HARD' && mode !== 'SOFT') || (props.completion && !condition.violated)) continue
      const key = props.completion ? rule.assessment_item_id : mode
      let group = groups.get(key)
      if (!group) {
        group = { key, label: rule.assessment_label, rules: [] }
        groups.set(key, group)
      }
      let displayRule = props.completion ? group.rules[0] : rulesByMode.get(mode)
      if (!displayRule) {
        displayRule = { assessment_label: rule.assessment_label, conditions: [] }
        group.rules.push(displayRule)
        if (!props.completion) rulesByMode.set(mode, displayRule)
      }
      const unitLabel = condition.unit === 'PERCENT' ? '%' : '人'
      const operator = condition.operator
      const formula = `${condition.grades.join(' + ')} ${(props.completion ? formulaSymbols[operator] : operatorLabels[operator]) || operator} ${condition.value}${unitLabel}`
      const limit = condition.target_people + (operator === 'LT' ? -1 : operator === 'GT' ? 1 : 0)
      const needLabel = props.completion ? `${thresholdLabels[operator] || '需'} ${limit} 人` : `需${operatorLabels[operator] || operator} ${condition.target_people} 人`
      let diffAction = ''
      let diffCount = ''
      let diffClass: TipCondition['diffClass'] = ''
      const diff = condition.diff + (condition.operator === 'LT' ? 1 : condition.operator === 'GT' ? -1 : 0)
      if (condition.violated && diff > 0) {
        diffAction = '需减少 '
        diffCount = String(diff)
        diffClass = 'distribution-tips__diff--error'
      } else if (condition.violated && diff < 0) {
        diffAction = '需增加 '
        diffCount = String(-diff)
        diffClass = 'distribution-tips__diff--warning'
      }
      displayRule.conditions.push({
        warning: props.completion ? mode : undefined,
        violated: condition.violated,
        formula,
        needLabel,
        current_people: condition.current_people,
        diffAction,
        diffCount,
        diffClass,
      })
    }
  }
  return [...groups.values()].filter(group => group.rules.length > 0).map(group => {
    if (!props.completion) return group
    const [rule] = group.rules
    const hard = rule.conditions.filter(condition => condition.warning === 'HARD')
    const soft = rule.conditions.filter(condition => condition.warning === 'SOFT')
    for (const conditions of [hard, soft]) {
      for (const condition of conditions.slice(1)) condition.warning = undefined
    }
    rule.conditions = [...hard, ...soft]
    return group
  })
})
</script>

<style scoped>
.performance-distribution-tips {
  display: flex;
  flex: none;
  min-width: 0;
  width: 100%;
  flex-direction: column;
  gap: 12px;
  margin: 0 0 16px;
  padding: 12px 24px 16px;
  box-sizing: border-box;
  border-radius: 4px;
  background: var(--color-bg-subtle);
  color: var(--color-text-primary);
}
.distribution-tips__head { position: relative; display: flex; align-items: center; justify-content: space-between; }
.distribution-tips__title { font-size: 14px; font-weight: 600; line-height: 22px; }
.distribution-tips__toggle { display: inline-flex; align-items: center; gap: 6px; padding: 0; border: 0; background: none; color: var(--color-action-primary); font-size: 14px; line-height: 22px; cursor: pointer; }
.distribution-tips__toggle-icon { display: block; width: 1em; height: 1em; transition: transform .2s ease; }
.distribution-tips__toggle-icon--down { transform: rotate(180deg); }
.distribution-tips__group { display: flex; flex-direction: column; gap: 12px; margin-top: 12px; }
.distribution-tips__group-title { margin: 0; font-size: 14px; font-weight: 600; line-height: 22px; }
.distribution-tips__rule { display: flex; flex-direction: column; }
.distribution-tips__condition { display: flex; align-items: flex-start; gap: var(--spacing-4); }
.distribution-tips__status-tag { display: inline-flex; align-items: center; flex: none; height: 20px; padding: 0 6px; box-sizing: border-box; border-radius: 4px; font-size: 12px; line-height: 20px; }
.distribution-tips__status-tag--success { background: var(--color-success-light); color: var(--color-success); }
.distribution-tips__status-tag--error { background: color-mix(in srgb, var(--color-danger) 10%, transparent); color: var(--color-danger); }
.distribution-tips__status-tag--warning { background: color-mix(in srgb, var(--color-warning) 10%, transparent); color: var(--color-warning); }
.distribution-tips__rule-body { min-width: 0; }
.distribution-tips__rule-heading { margin: 0 0 4px; font-size: 14px; font-weight: 600; line-height: 22px; }
.distribution-tips__rule-line { margin: 0; font-size: 14px; line-height: 24px; }
.distribution-tips__rule-formula { font-weight: 600; }
.distribution-tips__rule-line .distribution-tips__rule-state { color: var(--color-text-secondary); }
.distribution-tips__diff { font-style: normal; }
.distribution-tips__diff--error { color: var(--color-danger); font-style: normal; }
.distribution-tips__diff--warning { color: var(--color-warning); font-style: normal; }
.distribution-tips__note { margin: 12px 0 0; color: var(--color-text-secondary); font-size: 12px; line-height: 22px; }
.performance-distribution-tips--completion { gap: var(--spacing-3); padding: 0; margin: 0; background: transparent; }
.performance-distribution-tips--completion .distribution-tips__group { gap: var(--spacing-1); margin: 0; }
.performance-distribution-tips--completion .distribution-tips__rule { gap: var(--spacing-1); }
.distribution-tips__completion-label { margin-bottom: var(--spacing-1); }
</style>
