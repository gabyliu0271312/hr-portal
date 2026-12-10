import type { AggregateDimensionCard, AggregateDimensionKind, AggregateDimensionLanguage, AggregateDimensionSettings, AggregateTenureMapping } from '@/api/performance'

export const dimensionLabels: Record<AggregateDimensionKind, string> = { job_family: '序列', department: '部门', hire_date: '入职时间', position_level: '职级' }
export const languageLabels: Record<AggregateDimensionLanguage, string> = { 'zh-CN': '中文', 'en-US': 'English' }
export const defaultTenureId = 'tenure-default'

const duration = (amount: number, unit: 'month' | 'year' = 'month') => ({ amount, unit })
const tenure = (name: string, lower: AggregateTenureMapping['lower'], upper: AggregateTenureMapping['upper']): AggregateTenureMapping => ({ names: { 'zh-CN': name }, lower, upper })

export function initialTenureCard(): AggregateDimensionCard {
  return { id: defaultTenureId, names: { 'zh-CN': '司龄' }, rows: [
    tenure('1个月内', duration(0), duration(1)),
    tenure('1-3 个月（不含 3 个月）', duration(1), duration(3)),
    tenure('3-6 个月（不含 6 个月）', duration(3), duration(6)),
    tenure('6 个月 - 1 年（不含 1 年）', duration(6), duration(1, 'year')),
    tenure('1-3 年内（不含 3 年）', duration(1, 'year'), duration(3, 'year')),
    tenure('3 年以上', duration(3, 'year'), null),
  ] }
}

export function newMapping(kind: AggregateDimensionKind) {
  return kind === 'hire_date' ? tenure('', duration(0), duration(1)) : { names: {}, values: [] }
}

export function newCard(kind: AggregateDimensionKind): AggregateDimensionCard {
  return { id: `dim-${Array.from(crypto.getRandomValues(new Uint32Array(3)), part => part.toString(16)).join('-')}`, names: {}, rows: [newMapping(kind)] }
}

export function validationError(settings: AggregateDimensionSettings) {
  if (!settings.enabled) return ''
  for (const card of settings.cards) {
    if (!card.names['zh-CN']?.trim() || card.rows.some(row => !row.names['zh-CN']?.trim())) return '请填写中文名称与聚合维度值名称'
    if (card.rows.some(row => 'values' in row && !row.values.length)) return `请选择${dimensionLabels[settings.kind]}`
    if (card.rows.some(row => 'lower' in row && (!Number.isInteger(row.lower.amount) || (row.upper !== null && !Number.isInteger(row.upper.amount))))) return '请填写完整的入职时间区间'
  }
  return ''
}

export function errorMessage(cause: unknown, fallback: string) {
  const detail = (cause as { response?: { data?: { detail?: string | { message?: string } } } })?.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.message || fallback
}
