import type { AggregateDimensionCard, AggregateDimensionKind, AggregateDimensionLanguage, AggregateDimensionSettings, AggregateTenureMapping, AggregateValueMapping } from '@/api/performance'

export const dimensionLabels: Record<AggregateDimensionKind, string> = { job_family: '序列', department: '部门', hire_date: '入职时间', position_level: '职级' }
export const languageLabels: Record<AggregateDimensionLanguage, string> = { 'zh-CN': '中文', 'en-US': 'English' }

const duration = (amount: number, unit: 'month' | 'year' = 'month') => ({ amount, unit })
const tenure = (name: string, lower: AggregateTenureMapping['lower'], upper: AggregateTenureMapping['upper']): AggregateTenureMapping => ({ names: { 'zh-CN': name }, lower, upper })

export function initialTenureCard(): AggregateDimensionCard {
  return { id: 'tenure-default', names: { 'zh-CN': '司龄' }, rows: [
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

export function missingChineseName(names: AggregateDimensionCard['names']) {
  return !names['zh-CN']?.trim()
}

export function mappingValueError(row: AggregateValueMapping | AggregateTenureMapping, kind: AggregateDimensionKind) {
  if ('values' in row) return row.values.length ? '' : `请选择${dimensionLabels[kind]}`
  return !Number.isInteger(row.lower.amount) || (row.upper !== null && !Number.isInteger(row.upper.amount)) ? '请填写完整的入职时间区间' : ''
}

export function hasRequiredFieldErrors(settings: AggregateDimensionSettings) {
  return settings.enabled && settings.cards.some(card => missingChineseName(card.names) || card.rows.some(row => missingChineseName(row.names) || mappingValueError(row, settings.kind)))
}

export function errorMessage(cause: unknown, fallback: string) {
  const detail = (cause as { response?: { data?: { detail?: string | { message?: string } } } })?.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.message || fallback
}
